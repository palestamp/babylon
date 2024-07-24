import requests
import time
import logging

logger = logging.getLogger(__name__)


class RequestSession(requests.Session):

    def request(
        self,
        method,
        url,
        params=None,
        data=None,
        headers=None,
        cookies=None,
        files=None,
        auth=None,
        timeout=None,
        allow_redirects=True,
        proxies=None,
        hooks=None,
        stream=None,
        verify=None,
        cert=None,
        json=None,
    ):
        logger.debug(
            f"Before making HTTP request. url={url} method={method}"
            f"params={params} data={data}"
            f"headers={headers} json={json} timeout={timeout}"
        )
        start_time = time.time()
        response = super().request(
            method,
            url,
            params=params,
            data=data,
            headers=headers,
            cookies=cookies,
            files=files,
            auth=auth,
            timeout=timeout,
            allow_redirects=allow_redirects,
            proxies=proxies,
            hooks=hooks,
            stream=stream,
            verify=verify,
            cert=cert,
            json=json,
        )
        logger.debug(
            f"After making HTTP request with params url={url} method={method} "
            f"params={params} data={data} headers={headers} "
            f"json={json} timeout={timeout} "
            f"response_status_code={response.status_code} "
            f"response_headers={response.headers} total_time_taken={time.time() - start_time} seconds"
        )
        try:
            response.raise_for_status()
        except requests.HTTPError:
            logger.critical(
                f"HTTP request failed. url={url} method={method}"
                f"params={params} data={data} headers={headers}"
                f"json={json} response={response.text}"
                f"response_status_code={response.status_code}"
            )
        return response
