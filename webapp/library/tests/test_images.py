from django.test import TestCase


class UntrustedImageTests(TestCase):
    """fetch_image / prepare_scan_photo reject hostile URLs and files."""

    @staticmethod
    def _png(size: tuple[int, int] = (4, 4)) -> bytes:
        import io

        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", size, "red").save(out, "PNG")
        return out.getvalue()

    @staticmethod
    def _response(body=b"", status=200, headers=None, redirect=False):
        from unittest import mock

        response = mock.MagicMock()
        response.status_code = status
        response.is_redirect = redirect
        response.headers = headers or {"Content-Type": "image/png"}
        response.iter_content.return_value = [body[i : i + 100] for i in range(0, len(body), 100)]
        response.__enter__.return_value = response
        return response

    def _fetch(self, url, *responses, host="93.184.216.34"):
        from unittest import mock

        from library.images import fetch

        info = [(2, 1, 6, "", (host, 0))]
        with (
            mock.patch.object(fetch.socket, "getaddrinfo", return_value=info),
            mock.patch.object(fetch.http_client, "get", side_effect=list(responses)) as get,
        ):
            return fetch.fetch_image(url), get

    def test_fetches_a_public_image(self):
        blob = self._png()
        got, _ = self._fetch("https://example.com/a.png", self._response(blob))
        self.assertEqual(got, blob)

    def test_rejects_bad_schemes_and_private_hosts(self):
        from library.images.fetch import ImageRejected

        for url, host in [
            ("file:///etc/passwd", "93.184.216.34"),
            ("ftp://example.com/a.png", "93.184.216.34"),
            ("http://127.0.0.1/a.png", "127.0.0.1"),
            ("http://metadata/a.png", "169.254.169.254"),
            ("http://intranet/a.png", "10.0.0.5"),
            ("http://v6/a.png", "::1"),
        ]:
            with self.subTest(url=url), self.assertRaises(ImageRejected):
                self._fetch(url, self._response(self._png()), host=host)

    def test_rejects_redirect_to_private_host(self):
        from unittest import mock

        from library.images import fetch

        redirect = self._response(status=302, redirect=True, headers={"Location": "http://127.0.0.1/x"})
        infos = iter([[(2, 1, 6, "", ("93.184.216.34", 0))], [(2, 1, 6, "", ("127.0.0.1", 0))]])
        with (
            mock.patch.object(fetch.socket, "getaddrinfo", side_effect=lambda *a: next(infos)),
            mock.patch.object(fetch.http_client, "get", return_value=redirect) as get,
            self.assertRaises(fetch.ImageRejected),
        ):
            fetch.fetch_image("https://example.com/a.png")
        self.assertEqual(get.call_count, 1)

    def test_rejects_non_image_oversize_and_garbage(self):
        from library.images.fetch import ImageRejected

        cases = {
            "content type": self._response(b"<html>", headers={"Content-Type": "text/html"}),
            "declared size": self._response(headers={"Content-Type": "image/png", "Content-Length": str(10**9)}),
            "streamed size": self._response(b"x" * 5000),
            "not an image": self._response(b"not really a png"),
        }
        for name, response in cases.items():
            from unittest import mock

            from library.images import fetch

            with (
                self.subTest(name),
                mock.patch.object(fetch, "MAX_IMAGE_BYTES", 1000),
                self.assertRaises(ImageRejected),
            ):
                info = [(2, 1, 6, "", ("93.184.216.34", 0))]
                with (
                    mock.patch.object(fetch.socket, "getaddrinfo", return_value=info),
                    mock.patch.object(fetch.http_client, "get", return_value=response),
                ):
                    fetch.fetch_image("https://example.com/a.png", max_bytes=1000)

    def test_rejects_too_many_pixels(self):
        from unittest import mock

        from library.images import fetch

        with mock.patch.object(fetch, "MAX_IMAGE_PIXELS", 10), self.assertRaises(fetch.ImageRejected):
            fetch._verify(self._png((4, 4)))

    def test_prepare_scan_photo_downscales_and_rejects_non_images(self):
        import io

        from PIL import Image

        from library.images.fetch import ImageRejected, prepare_scan_photo

        blob, content_type = prepare_scan_photo(self._png((3000, 100)))
        self.assertEqual(content_type, "image/jpeg")
        with Image.open(io.BytesIO(blob)) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(img.size[0], 2000)
        with self.assertRaises(ImageRejected):
            prepare_scan_photo(b"hello")
