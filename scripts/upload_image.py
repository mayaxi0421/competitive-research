# scripts/upload_image.py
# 上传图片到飞书云盘，返回 file_token
# 用法: python upload_image.py <image_path>
#
# 注意：lark-cli drive +upload 要求相对路径，脚本会自动切换到文件所在目录执行

import sys
import subprocess
import json
import os


def upload_to_lark(image_path: str) -> str:
    image_path = os.path.abspath(image_path)
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"文件不存在: {image_path}")

    file_dir = os.path.dirname(image_path)
    file_name = os.path.basename(image_path)

    result = subprocess.run(
        ["lark-cli", "drive", "+upload", "--file", f"./{file_name}"],
        capture_output=True,
        text=True,
        cwd=file_dir,
    )

    if result.returncode != 0:
        raise RuntimeError(f"上传失败: {result.stderr or result.stdout}")

    data = json.loads(result.stdout)

    if not data.get("ok"):
        err = data.get("error", {})
        raise RuntimeError(f"上传失败: {err.get('message', data)}")

    file_token = data["data"]["file_token"]
    print(f"上传成功，file_token: {file_token}")
    return file_token


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python upload_image.py <image_path>", file=sys.stderr)
        sys.exit(1)

    token = upload_to_lark(sys.argv[1])
    print(token)
