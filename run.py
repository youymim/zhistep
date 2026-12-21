"""Run the private classroom locally, optionally opening it once ready."""
import argparse
from http.client import HTTPConnection, HTTPException
from threading import Thread
from time import sleep
import webbrowser

import uvicorn

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}/"


def probe():
    """Do not follow redirects or send a local request through the user's proxy."""
    connection = HTTPConnection(HOST, PORT, timeout=0.5)
    try:
        connection.connect()
    except OSError:
        return "absent"
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        if response.status == 200 and "<title>知阶 ZhiStep</title>".encode() in response.read(8192):
            return "ready"
    except (OSError, HTTPException):
        pass
    finally:
        connection.close()
    return "occupied"


def open_page():
    try:
        if webbrowser.open(URL):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f"请手动在浏览器打开 {URL}", flush=True)


def open_when_ready():
    for _ in range(100):
        if probe() == "ready":
            open_page()
            return
        sleep(0.1)
    print(f"浏览器尚未打开，服务启动后请访问 {URL}", flush=True)


def main(open_browser):
    if open_browser:
        state = probe()
        if state == "ready":
            print(f"知阶已在运行，打开现有课堂 {URL}", flush=True)
            open_page()
            return 0
        if state == "occupied":
            print(f"端口 {PORT} 已被其他程序占用。请先检查并关闭占用该端口的程序，再重新启动。")
            return 1
        print(f"正在启动 {URL}  请保留本窗口，按 Ctrl+C 可停止课堂。", flush=True)
        Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("classroom.server:app", host=HOST, port=PORT, proxy_headers=False, access_log=False)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open-browser", action="store_true")
    raise SystemExit(main(parser.parse_args().open_browser))
