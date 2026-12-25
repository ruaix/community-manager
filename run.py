import os
import threading
import time
import webbrowser

import uvicorn


def main():
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    open_browser = os.environ.get("OPEN_BROWSER", "1") == "1"

    url = f"http://{host}:{port}"
    print("=" * 56)
    print("  小区综合管理系统 (Community Manager) 正在启动...")
    print(f"  本地访问地址: {url}")
    print("  默认管理员账号: admin / Admin@123")
    print("=" * 56)

    if open_browser and host in ("127.0.0.1", "localhost"):
        def _open():
            time.sleep(1.2)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run("backend.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
