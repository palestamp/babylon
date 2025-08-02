from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from .models import SavedSearch, FoundItem
from .services import VintedClient, VintedDataItem
from .services.search_scheduler import SearchScheduler

logger = logging.getLogger(__name__)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def execute_searches(request: Request) -> Response:
    """
    Execute due searches and return results.
    
    POST /api/scraper/execute-searches/
    
    Optional parameters:
    - max_searches: Maximum number of searches to execute (default: 10)
    - force: Execute all active searches regardless of schedule (default: false)
    - search_id: Execute specific search by ID
    """
    try:
        # Extract parameters from request
        max_searches = int(request.data.get("max_searches", 10))
        force = request.data.get("force", False)
        search_id = request.data.get("search_id")
        
        # Validate parameters
        if max_searches > 50:
            return Response(
                {
                    "status": "error",
                    "message": "max_searches cannot exceed 50",
                    "data": {},
                    "errors": ["Maximum allowed searches per request is 50"]
                },
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Initialize services
        vinted_client = VintedClient("www.vinted.nl")
        scheduler = SearchScheduler()
        
        # Get searches to execute
        searches = _get_searches_to_execute(search_id, force, scheduler, max_searches)
        
        if not searches.exists():
            return Response(
                {
                    "status": "success",
                    "message": "No searches found to execute",
                    "data": {
                        "searches_executed": 0,
                        "searches_successful": 0,
                        "searches_failed": 0,
                        "total_items_found": 0,
                        "execution_time": "0.0s"
                    },
                    "errors": []
                },
                status=status.HTTP_200_OK
            )
        
        # Execute searches and track time
        start_time = time.time()
        execution_results = _execute_searches(searches, vinted_client)
        execution_time = time.time() - start_time
        
        # Prepare response
        response_data = {
            "status": "success",
            "message": f"Successfully executed {execution_results['successful']} out of {execution_results['total']} searches",
            "data": {
                "searches_executed": execution_results['total'],
                "searches_successful": execution_results['successful'],
                "searches_failed": execution_results['failed'],
                "total_items_found": execution_results['items_found'],
                "execution_time": f"{execution_time:.1f}s"
            },
            "errors": execution_results['errors']
        }
        
        if execution_results['failed'] > 0:
            response_data["status"] = "partial_success"
            
        return Response(response_data, status=status.HTTP_200_OK)
        
    except Exception as e:
        logger.exception("Error in execute_searches API view")
        return Response(
            {
                "status": "error",
                "message": "Internal server error occurred",
                "data": {},
                "errors": [str(e)]
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def search_status(request: Request) -> Response:
    """
    Get status of searches - due searches count and recent execution stats.
    
    GET /api/scraper/search-status/
    """
    try:
        scheduler = SearchScheduler()
        due_searches = scheduler.get_due_searches()
        
        # Get recent execution stats
        recent_items = FoundItem.objects.select_related('search').order_by('-scraped_at')[:10]
        
        # Active searches stats
        active_searches = SavedSearch.objects.filter(is_active=True)
        total_active = active_searches.count()
        searches_with_errors = active_searches.filter(error_count__gt=0).count()
        
        return Response(
            {
                "status": "success",
                "message": "Search status retrieved successfully",
                "data": {
                    "due_searches_count": due_searches.count(),
                    "total_active_searches": total_active,
                    "searches_with_errors": searches_with_errors,
                    "recent_items_count": recent_items.count(),
                    "recent_items": [
                        {
                            "id": item.id,
                            "title": item.title,
                            "price": str(item.price),
                            "search_query": item.search.search_query[:50] + "..." if len(item.search.search_query) > 50 else item.search.search_query,
                            "scraped_at": item.scraped_at.isoformat()
                        }
                        for item in recent_items
                    ]
                },
                "errors": []
            },
            status=status.HTTP_200_OK
        )
        
    except Exception as e:
        logger.exception("Error in search_status API view")
        return Response(
            {
                "status": "error",
                "message": "Internal server error occurred",
                "data": {},
                "errors": [str(e)]
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


def _get_searches_to_execute(
    search_id: int | None,
    force: bool,
    scheduler: SearchScheduler,
    max_searches: int,
) -> Any:
    """Get the queryset of searches to execute."""
    if search_id:
        try:
            search = SavedSearch.objects.get(id=search_id, is_active=True)
            return SavedSearch.objects.filter(id=search_id)
        except SavedSearch.DoesNotExist:
            return SavedSearch.objects.none()
    elif force:
        return SavedSearch.objects.filter(is_active=True)[:max_searches]
    else:
        return scheduler.get_due_searches()[:max_searches]


def _execute_searches(searches, vinted_client: VintedClient) -> Dict[str, Any]:
    """Execute searches and return summary results."""
    total = searches.count()
    successful = 0
    failed = 0
    total_items_found = 0
    errors: List[str] = []
    
    for search in searches:
        try:
            result = _execute_single_search(search, vinted_client)
            if result["success"]:
                successful += 1
                total_items_found += result["items_found"]
            else:
                failed += 1
                errors.append(f"Search '{search.search_query[:30]}...': {result['error']}")
        except Exception as e:
            failed += 1
            error_msg = str(e)[:100]
            errors.append(f"Search '{search.search_query[:30]}...': {error_msg}")
            logger.exception(f"Error executing search {search.id}")
    
    return {
        "total": total,
        "successful": successful,
        "failed": failed,
        "items_found": total_items_found,
        "errors": errors
    }


def _execute_single_search(search: SavedSearch, scraper: VintedClient) -> Dict[str, Any]:
    """Execute a single search and return result summary."""
    try:
        # Execute the templated search
        results = _execute_templated_search(search, scraper)
        
        with transaction.atomic():
            # Update search schedule
            search.update_next_execution()
            
            if not results:
                return {
                    "success": True,
                    "error": "No items found",
                    "items_found": 0,
                }
            
            # Store results in database
            items_stored = _store_search_results(search, results)
            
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


def _execute_templated_search(search: SavedSearch, scraper: VintedClient) -> List[VintedDataItem]:
    """Execute a search with template expansion."""
    out = []
    for query in search.queries():
        results = scraper.search(query, catalog_ids=[2312])
        out.extend(results)
    return out


def _store_search_results(search: SavedSearch, results: List[VintedDataItem]) -> int:
    """Store scraped results in the database, avoiding duplicates."""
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
