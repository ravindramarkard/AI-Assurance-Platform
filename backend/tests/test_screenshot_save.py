import asyncio
import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image

from app import agent_runner


def _tiny_png_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(10, 20, 30)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class TestScreenshotSave(unittest.IsolatedAsyncioTestCase):
    async def test_save_latest_does_not_create_live_files(self):
        with tempfile.TemporaryDirectory() as td:
            shots = Path(td)
            b64 = _tiny_png_b64()
            with patch("app.agent_runner.blob_store.put_session_blob", new_callable=AsyncMock) as put:
                rel = await agent_runner._save_latest("sess-1", shots, b64)
            self.assertEqual(rel, "screenshots/latest.png")
            self.assertTrue((shots / "latest.png").is_file())
            self.assertEqual(list(shots.glob("live_*.png")), [])
            put.assert_awaited()

    async def test_save_shot_creates_numbered_step_and_latest(self):
        with tempfile.TemporaryDirectory() as td:
            shots = Path(td)
            b64 = _tiny_png_b64()
            with (
                patch("app.agent_runner.blob_store.put_session_blob", new_callable=AsyncMock),
                patch(
                    "app.agent_runner.blob_store.count_session_blobs_like",
                    new_callable=AsyncMock,
                ) as count,
            ):
                count.return_value = 0
                rel = await agent_runner._save_shot("sess-1", shots, "step", b64)
                self.assertEqual(rel, "screenshots/step_0000.png")
                self.assertTrue((shots / "latest.png").is_file())
                self.assertTrue((shots / "step_0000.png").is_file())
                count.return_value = 1
                rel2 = await agent_runner._save_shot("sess-1", shots, "step", b64)
                self.assertEqual(rel2, "screenshots/step_0001.png")


if __name__ == "__main__":
    unittest.main()
