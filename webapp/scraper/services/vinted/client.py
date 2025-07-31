from datetime import datetime, timezone
from typing import List, Optional
import logging

import requests

logger = logging.getLogger(__name__)

VINTED_API_URL = f"/api/v2"
VINTED_PRODUCTS_ENDPOINT = "catalog/items"


class Requester:
    def __init__(self, locale):
        self.VINTED_AUTH_URL = f"https://{locale}/"
        self.HEADER = {
            "User-Agent": "Mozilla/5.0 (Windows NT 11.0; Win64; x64)",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9",
            "Referer": "https://www.google.com/",
            "Connection": "keep-alive",
            "Host": f"{locale}",
        }

        self.MAX_RETRIES = 3
        self.session = requests.Session()
        self.session.headers.update(self.HEADER)

    def get(self, url, params=None) -> requests.Response:  # type: ignore
        """
        Perform a http get request.
        :param url: str
        :param params: dict, optional
        :return: dict
            Json format
        """
        tried = 0
        while tried < self.MAX_RETRIES:
            tried += 1
            with self.session.get(url, params=params) as response:

                if response.status_code == 401 and tried < self.MAX_RETRIES:
                    print(f"Cookies invalid retrying {tried}/{self.MAX_RETRIES}")
                    self.set_cookies()

                elif response.status_code == 200 or tried == self.MAX_RETRIES:
                    return response

    def set_cookies(self):
        self.session.cookies.clear_session_cookies()

        try:
            self.session.head(self.VINTED_AUTH_URL)
            print("Cookies set!")

        except Exception as e:
            print(f"There was an error fetching cookies for vinted\n Error : {e}")


class Item:
    def __init__(self, data):
        self.raw_data = data
        self.id = data["id"]
        self.title = data["title"]
        self.brand_title = data["brand_title"]
        self.size_title = data.get("size_title")
        self.currency = data["price"]["currency_code"]
        self.price = data["price"]["amount"]
        self.photo = data["photo"]["url"]
        self.url = data["url"]
        self.created_at_ts = datetime.fromtimestamp(
            data["photo"]["high_resolution"]["timestamp"], tz=timezone.utc
        )
        self.raw_timestamp = data["photo"]["high_resolution"]["timestamp"]

    def __eq__(self, other):
        return self.id == other.id

    def __hash__(self):
        return hash(("id", self.id))


class Client:
    def __init__(self, locale):
        """
        Initialises Vinted search client

        Args:
            locale (str): Vinted site domain (e.g: www.vinted.nl)
        """
        self.locale = locale
        self.requester = Requester(locale)

    def search(
        self,
        query: str,
        limit: int = 20,
        page: int = 1,
        catalog_ids: Optional[List[int]] = None,
    ) -> List[Item]:
        """
        Retrieves items from a given search url on vited.

        Args:
            url (str): The url of the research on vinted.
            nbrItems (int): Number of items to be returned (default 20).
            page (int): Page number to be returned (default 1).

        """

        url = f"https://{self.locale}{VINTED_API_URL}/{VINTED_PRODUCTS_ENDPOINT}"
        logger.info("Executing search: {}".format(query))
        response = self.requester.get(
            url=url,
            params={
                "search_text": query,
                "catalog_ids": ",".join(map(str, catalog_ids) if catalog_ids else []),
                "page": page,
                "per_page": limit,
                # "time": 123,
            },
        )

        response.raise_for_status()
        items = response.json()
        items = items["items"]
        return [Item(_item) for _item in items]
