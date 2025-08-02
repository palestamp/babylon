from __future__ import annotations

import typing as t
import logging
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from scraper.models import SavedSearch, FoundItem
from scraper.services import VintedClient, VintedDataItem
from scraper.services.search_scheduler import SearchScheduler

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """
    Management command to execute due Vinted searches and store results.

    Follows the established pattern from existing management commands in the library app.
    """

    help = "Execute due Vinted searches and store results in the database"

    def add_arguments(self, parser) -> None:
        """Add command line arguments following existing patterns."""
        parser.add_argument(
            "--search-id",
            type=int,
            help="Execute a specific search by ID instead of due searches",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be executed without actually running searches",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Execute all active searches regardless of schedule",
        )
        parser.add_argument(
            "--max-searches",
            type=int,
            default=50,
            help="Maximum number of searches to execute (default: 50)",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=10,
            help="Number of searches to process in each batch (default: 10)",
        )
        parser.add_argument(
            "--delay",
            type=int,
            default=5,
            help="Delay in seconds between search executions (default: 5)",
        )
        parser.add_argument(
            "--ignore-errors",
            action="store_true",
            help="Continue processing even if individual searches fail",
        )

    def handle(self, *args, **options) -> None:
        """Main command execution logic."""
        try:
            # Initialize services
            vinted_client = VintedClient("www.vinted.nl")
            scheduler = SearchScheduler()

            # Extract options
            search_id = options.get("search_id")
            force = options["force"]
            max_searches = options["max_searches"]
            batch_size = options["batch_size"]
            delay = options["delay"]
            ignore_errors = options["ignore_errors"]

            # Get searches to execute
            searches = self._get_searches_to_execute(
                search_id, force, scheduler, max_searches
            )

            if not searches.exists():
                self.stdout.write(self.style.WARNING("No searches found to execute"))
                return

            total_searches = searches.count()
            self.stdout.write(f"Found {total_searches} searches to execute")

            # Execute searches in batches
            self._execute_searches_in_batches(
                searches,
                vinted_client,
                batch_size,
                delay,
                ignore_errors,
            )

        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("\nOperation interrupted by user"))
        except Exception as e:
            logger.exception("Error in execute_due_searches command")
            raise CommandError(f"Command failed: {str(e)}")

    def _get_searches_to_execute(
        self,
        search_id: t.Optional[int],
        force: bool,
        scheduler: SearchScheduler,
        max_searches: int,
    ) -> t.Any:
        """Get the queryset of searches to execute."""
        if search_id:
            try:
                search = SavedSearch.objects.get(id=search_id)
                if not search.is_active:
                    self.stdout.write(
                        self.style.WARNING(f"Search {search_id} is inactive")
                    )
                return SavedSearch.objects.filter(id=search_id)
            except SavedSearch.DoesNotExist:
                raise CommandError(f"Search with ID {search_id} not found")
        elif force:
            self.stdout.write("Forcing execution of all active searches")
            return SavedSearch.objects.filter(is_active=True)[:max_searches]
        else:
            return scheduler.get_due_searches()[:max_searches]

    def _execute_searches_in_batches(
        self,
        searches,
        scraper: VintedClient,
        batch_size: int,
        delay: int,
        ignore_errors: bool,
    ) -> None:
        """Execute searches in batches with progress reporting."""
        import time

        total_searches = searches.count()
        processed = 0
        successful = 0
        failed = 0

        # Process in batches
        for i in range(0, total_searches, batch_size):
            batch = searches[i : i + batch_size]

            self.stdout.write(
                f"\nProcessing batch {i // batch_size + 1} "
                f"({i + 1}-{min(i + batch_size, total_searches)} of {total_searches})"
            )

            for search in batch:
                processed += 1
                try:
                    result = self._execute_single_search(search, scraper)
                    if result["success"]:
                        successful += 1
                        self.stdout.write(
                            self.style.SUCCESS(
                                f"  ✓ [{processed}/{total_searches}] "
                                f"{search.search_query[:50]}... "
                                f"({result['items_found']} items)"
                            )
                        )
                    else:
                        failed += 1
                        self.stdout.write(
                            self.style.ERROR(
                                f"  ✗ [{processed}/{total_searches}] "
                                f"{search.search_query[:50]}... "
                                f"(failed: {result['error']})"
                            )
                        )
                        if not ignore_errors:
                            break

                except Exception as e:
                    failed += 1
                    error_msg = str(e)[:100]
                    self.stdout.write(
                        self.style.ERROR(
                            f"  ✗ [{processed}/{total_searches}] "
                            f"{search.search_query[:50]}... "
                            f"(error: {error_msg})"
                        )
                    )

                    if not ignore_errors:
                        raise CommandError(
                            f"Search execution failed for '{search.search_query}': {e}"
                        )

                # Delay between searches to be respectful
                if delay > 0 and processed < total_searches:
                    time.sleep(delay)

        # Final summary
        self._print_execution_summary(processed, successful, failed)

    def _execute_templated_search(
        self, search: SavedSearch, scraper: VintedClient
    ) -> t.List[VintedDataItem]:
        out = []
        for query in search.queries():
            results = scraper.search(query, catalog_ids=[2312])
            out.extend(results)
        return out

    def _execute_single_search(
        self, search: SavedSearch, scraper: VintedClient
    ) -> t.Dict[str, t.Any]:
        """
        Execute a single search and return result summary.

        Returns:
            Dictionary with success status, items found, and error info
        """
        try:
            results = self._execute_templated_search(search, scraper)

            with transaction.atomic():
                # Execute the search
                search.update_next_execution()

                if not results:
                    return {
                        "success": True,
                        "error": "No items found",
                        "items_found": 0,
                    }

                # Store results in database
                items_stored = self._store_search_results(search, results)

                # Update search schedule on success

                logger.info(
                    f"Successfully executed search '{search.search_query}'",
                    extra={
                        "search_id": search.id,
                        "items_found": len(results),
                        "items_stored": items_stored,
                    },
                )

                return {"success": True, "error": None, "items_found": items_stored}

        except Exception as e:
            search.increment_error_count()
            logger.exception(
                f"Error executing search '{search.search_query}'",
                extra={"search_id": search.id},
            )
            return {"success": False, "error": str(e), "items_found": 0}

    def _print_execution_summary(
        self, processed: int, successful: int, failed: int
    ) -> None:
        """Print final execution summary."""
        self.stdout.write("\n" + "=" * 50)
        self.stdout.write("EXECUTION SUMMARY")
        self.stdout.write("=" * 50)
        self.stdout.write(f"Total processed: {processed}")
        self.stdout.write(self.style.SUCCESS(f"Successful: {successful}"))
        if failed > 0:
            self.stdout.write(self.style.ERROR(f"Failed: {failed}"))

        success_rate = (successful / processed * 100) if processed > 0 else 0
        self.stdout.write(f"Success rate: {success_rate:.1f}%")

        if successful > 0:
            self.stdout.write(
                self.style.SUCCESS(f"\n✓ Successfully executed {successful} searches")
            )
        if failed > 0:
            self.stdout.write(
                self.style.WARNING(
                    f"⚠ {failed} searches failed - check logs for details"
                )
            )

    def _store_search_results(
        self, search: SavedSearch, results: t.List[VintedDataItem]
    ) -> int:
        """
        Store scraped results in the database.

        Args:
            search: The SavedSearch instance
            results: List of VintedDataItem dictionaries

        Returns:
            Number of items actually stored (excluding duplicates)
        """
        items_stored = 0

        for item_data in results:
            # Check if item already exists to avoid duplicates
            if not FoundItem.objects.filter(source_item_id=item_data.id).exists():
                FoundItem.objects.create(
                    search=search,
                    source_item_id=item_data.id,
                    title=item_data.title,
                    price=item_data.price,
                    url=item_data.url,
                    image_url=item_data.photo,
                )
                items_stored += 1

        return items_stored
