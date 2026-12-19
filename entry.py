"""OpenAgent command line entry point. Consume one bounded JSON object via stdin."""
import base64
import json
import os
from pathlib import Path
import secrets
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))


def save_image(data):
    root = Path(os.getenv("OASN_OUTPUT_ROOT") or ("/openagent/.platform/out"
                if Path("/opt/openagent/platform").exists() else "/oasn/out"))
    if not root.is_absolute() or '..' in root.parts or root.is_symlink() or not str(root).isprintable():
        raise ValueError
    root.mkdir(exist_ok=True,mode=0o700)
    dst = root / ("Zhunaer-"+secrets.token_hex(10)+".jpg")
    with dst.open("xb") as f:
        f.write(base64.b64decode(data.split(",",1)[1],validate=True))
    return dst


def main():
    if sys.argv[1:] == ["--web"]:
        from zhunaer.server import main as serve
        sys.argv[1:] = ["--platform"]
        serve()
        return
    from zhunaer.engine import run
    os.umask(0o077)
    request = json.loads(sys.stdin.buffer.read(8193))
    if type(request) is not dict or set(request)-{'text','url','visual'} or type(request.get('visual',True)) is not bool:
        raise ValueError
    result = run(**request)
    attachments=[]
    for row in result['items']:
        row.pop("preview",None)
        row["evidence"]=[]
        for img in row.pop("gallery",[]):
            if img['annotations'] and len(attachments)<4:
                dst=save_image(img['preview'])
                attachments.append(dst)
                row["evidence"].append(dict(image=dst.name,labels=[x['label'] for x in img['annotations']]))
        row.pop('annotations',None)
        row.pop('description',None)
    print(json.dumps(result,ensure_ascii=False))
    for path in attachments:
        print("MEDIA:"+str(path))


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,TypeError,RecursionError):
        print('{"error":"请确认需求、详情地址和附件保存位置。本次未能完成。"}')
        sys.exit(1)
