"""Privacy and geometry tests use artificial OCR rows, never listing images."""
import unittest
from unittest.mock import patch

from zhunaer import ocr


def row(text, x=0.3, y=0.4, w=0.06, h=0.02):
    return {"text": text, "x": x, "y": y, "w": w, "h": h}


_JPEG = b"\xff\xd8\xff" + b"0" * 32


class OCRTests(unittest.TestCase):
    def test_mac_only(self):
        with patch.object(ocr.sys, "platform", "linux"), patch.object(ocr, "_read") as read:
            self.assertEqual(ocr.locate(_JPEG, ["车库"]), [])
            read.assert_not_called()

    def test_no_decode_when_unnecessary(self):
        with patch.object(ocr.sys, "platform", "darwin"), patch.object(ocr, "_read") as read:
            self.assertEqual(ocr.locate(_JPEG, []), [])
            self.assertEqual(ocr.locate(_JPEG, ["近地铁"]), [])
            self.assertEqual(ocr.locate(b"not an image", ["车库"]), [])
            self.assertEqual(ocr.locate(_JPEG + bytes(ocr._MAX_BYTES), ["车库"]), [])
            read.assert_not_called()

    def test_text_not_room_outline(self):
        rows = [row("车房"), row("48.39m", 0.29, 0.421, 0.08), row("阳台1"), row("车位")]
        with patch.object(ocr.sys, "platform", "darwin"), patch.object(ocr, "_read", return_value=rows):
            marks = ocr.locate(_JPEG, ["独立车库", "内门入户"])
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0]["label"], "车房 48.39")
        self.assertEqual(marks[0]["source"], "图中文字")
        for k, expected in (("x", 0.29), ("y", 0.4), ("w", 0.08), ("h", 0.041)):
            self.assertAlmostEqual(marks[0][k], expected)

    def test_no_unrelated_numbers_or_extra_text(self):
        rows = [row("车库"), row("88.22㎡", 0.55, 0.421), row("车库电话123456"),
                row("车位"), row("阳台2"), row("卫生间"), row("阳台", x=float("nan"))]
        with patch.object(ocr.sys, "platform", "darwin"), patch.object(ocr, "_read", return_value=rows):
            marks = ocr.locate(_JPEG, ["车库入户", "阳台", "独卫"])
        self.assertEqual([m["label"] for m in marks], ["车库", "阳台2", "卫生间"])

    def test_missing_swift_and_busy_worker(self):
        with patch.object(ocr.sys, "platform", "darwin"), patch.object(ocr, "_build", side_effect=FileNotFoundError):
            self.assertEqual(ocr.locate(_JPEG, ["车库"]), [])
        with patch.object(ocr.sys, "platform", "darwin"), patch.object(ocr, "_WORKER") as gate:
            gate.acquire.return_value = False
            self.assertEqual(ocr.locate(_JPEG, ["车库"]), [])
            gate.release.assert_not_called()


if __name__ == "__main__":
    unittest.main()
