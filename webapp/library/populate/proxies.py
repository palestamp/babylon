import requests


class ProxyRotator:
    def __init__(self):
        self.unchecked = set()
        self.working = None

        self._update_list()

    def _update_list(self):
        res = requests.get(
            "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/all/data.json"
        ).json()

        self.unchecked = set([p["proxy"] for p in res if p["protocol"] == "http"])

    def invalidate(self):
        self.working = None

    def get_working(self):
        if self.working:
            return self.working

        while True:
            if len(self.unchecked) == 0:
                self._update_list()

            for proxy in list(self.unchecked):
                self.unchecked.discard(proxy)
                print("testing", proxy)
                if self.test(proxy):
                    print("working")
                    self.working = proxy
                    return proxy

    def test(self, proxy):
        try:
            response = requests.get(
                "http://ident.me/",
                proxies={"http": proxy},
                timeout=10,
            )
            if response.status_code >= 400:
                return True
        except Exception as e:
            pass

        return False
