import httpx
import pytest

pytestmark = pytest.mark.api

# The smallest valid PNG: a 1x1 transparent pixel.
PIXEL_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


class TestAvatar:
    @pytest.mark.parametrize("content_type", ["image/png", "image/jpeg", "image/webp"])
    def test_uploads_and_serves_images(
        self, api: httpx.Client, content_type: str, observer
    ) -> None:
        with observer.step("Upload the photo"):
            response = api.post(
                "/api/profile/avatar",
                content=PIXEL_PNG,
                headers={"content-type": content_type, "x-filename": "me%20at%20camp.png"},
            )
            assert response.status_code == 201
            assert response.json() == {"name": "me at camp.png", "size": len(PIXEL_PNG)}
        with observer.step("Download it again"):
            served = api.get("/api/profile/avatar")
            assert served.headers["content-type"] == content_type
            assert served.content == PIXEL_PNG
            observer.attach("served avatar", served.content, mime_type=content_type)
        assert api.get("/api/me").json()["avatar"] == {
            "name": "me at camp.png",
            "size": len(PIXEL_PNG),
        }

    @pytest.mark.parametrize("content_type", ["image/gif", "application/pdf", "text/plain"])
    def test_rejects_unsupported_types(self, api: httpx.Client, content_type: str) -> None:
        response = api.post(
            "/api/profile/avatar", content=b"x", headers={"content-type": content_type}
        )
        assert response.status_code == 415

    def test_rejects_files_over_one_megabyte(self, api: httpx.Client) -> None:
        response = api.post(
            "/api/profile/avatar",
            content=b"\0" * (1024 * 1024 + 1),
            headers={"content-type": "image/png"},
        )
        assert response.status_code == 413
        assert response.json() == {"error": "File is larger than 1 MB"}

    @pytest.mark.skip(reason="ACME-210: HEIC uploads are not supported yet")
    def test_accepts_heic_photos(self, api: httpx.Client) -> None:
        response = api.post(
            "/api/profile/avatar", content=b"heic", headers={"content-type": "image/heic"}
        )
        assert response.status_code == 201
