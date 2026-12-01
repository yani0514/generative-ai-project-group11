"""Week 6 homework: a local A2A-style channel implementing the lab's five paths.

Run python 04_a2a_homework.py. All tasks and their status live in the child
process until it exits. This exercise implements a subset of A2A concepts.
"""

import json
import multiprocessing as mp
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


GLOSSARY = {"opening hours": "heures d'ouverture",
            "waste collection": "collecte des dechets"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, value):
        body = json.dumps(value).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass  # The client may have timed out. Its task is still available.

    def do_GET(self):
        if self.path == "/.well-known/agent.json":
            self.send_json(200, {
                "name": "desk-translator", "url": self.server.base_url,
                "skills": [{"id": "translate", "inputModes": ["text/plain"],
                            "outputModes": ["text/plain"]}],
            })
            return
        prefix = "/tasks/"
        if self.path.startswith(prefix):
            with self.server.lock:
                task = self.server.tasks.get(self.path[len(prefix):])
            if task is not None:
                self.send_json(200, task)
                return
        self.send_json(404, {"error": "unknown task or route"})

    def do_POST(self):
        if self.path != "/tasks":
            self.send_json(404, {"error": "unknown route"})
            return
        try:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            task_id = request["taskId"]
            text = request["message"]["parts"][0]["text"]
            if (request["skill"] != "translate" or not isinstance(text, str)
                    or not isinstance(task_id, str) or not task_id or "/" in task_id):
                raise ValueError
        except (ValueError, KeyError, TypeError, IndexError):
            self.send_json(400, {"error": "expected a task ID, translate skill and text part"})
            return

        with self.server.lock:
            previous = self.server.tasks.get(task_id)
            if previous is None:
                self.server.tasks[task_id] = {"taskId": task_id, "state": "working"}
        if previous is not None:
            self.send_json(409, {"error": "task ID already submitted"})
            return

        if text == "waste collection":
            time.sleep(1)  # Deliberately exceed the short client timeout.
        if text == "collection map":
            parts = [{"data": {"map": "collection-zones"}}]  # Modality mismatch.
        elif text in GLOSSARY:
            parts = [{"text": GLOSSARY[text]}]
        else:
            parts = []
        if parts:
            task = {"taskId": task_id, "state": "completed", "artifact": {"parts": parts}}
        else:
            task = {"taskId": task_id, "state": "failed", "error": "term absent from glossary"}
        with self.server.lock:
            self.server.tasks[task_id] = task
        self.send_json(200, task)


def serve(ready):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.base_url = f"http://127.0.0.1:{server.server_port}"
        server.tasks = {}
        server.lock = threading.Lock()
        ready.send(server.base_url)
        ready.close()
        server.serve_forever()


def request_json(url, payload=None, timeout=3):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def dispatch(card, skill, task_id, text, timeout=3):
    if not any(item["id"] == skill for item in card["skills"]):
        if skill == "summarize":
            return {"taskId": task_id, "state": "local", "text": text.partition("\n")[0].strip()}
        return {"taskId": task_id, "state": "unsupported"}
    try:
        return request_json(card["url"] + "/tasks", {
            "taskId": task_id, "skill": skill, "message": {"parts": [{"text": text}]},
        }, timeout)
    except TimeoutError:
        pass
    except urllib.error.URLError as error:
        if not isinstance(error.reason, TimeoutError):
            raise
    return {"taskId": task_id, "state": "timed_out"}


def describe(task):
    if task["state"] == "failed":
        return "degraded: refer to desk staff (" + task["error"] + ")"
    parts = task["artifact"]["parts"]
    text = [p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
            and p["text"]]
    return "\n".join(text) if text else "mismatch: expected a text artifact"


def exercise(base_url):
    card = request_json(base_url + "/.well-known/agent.json")
    print(f"Discovered {card['name']}. Skills: {[s['id'] for s in card['skills']]}")

    success = dispatch(card, "translate", "desk-1", "opening hours")
    assert success["state"] == "completed" and describe(success) == GLOSSARY["opening hours"]
    print(f"desk-1 completed: {describe(success)}")

    local = dispatch(card, "summarize", "desk-2", "The desk is open.\nBring your form.")
    assert local["state"] == "local" and local["text"] == "The desk is open."
    try:
        request_json(base_url + "/tasks/desk-2")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
    else:
        raise AssertionError("The unsupported skill created a remote task.")
    print(f"desk-2 summarized locally: {local['text']} Remote task lookup: 404.")

    failed = dispatch(card, "translate", "desk-3", "planning permit")
    assert failed["state"] == "failed" and "error" in failed
    print(f"desk-3 failed: {describe(failed)}")

    slow = dispatch(card, "translate", "desk-4", "waste collection", timeout=0.1)
    assert slow["state"] == "timed_out"
    status_url = base_url + "/tasks/" + slow["taskId"]
    status = request_json(status_url)
    print(f"{slow['taskId']} timed out after 0.1 s. Its retained ID returned {status['state']}.")
    deadline = time.monotonic() + 5
    while status["state"] == "working" and time.monotonic() < deadline:
        time.sleep(0.05)
        status = request_json(status_url)
    assert status["taskId"] == slow["taskId"] and status["state"] == "completed"
    assert describe(status) == GLOSSARY["waste collection"]
    print(f"{status['taskId']} completed on status lookup: {describe(status)}")

    data = dispatch(card, "translate", "desk-5", "collection map")
    assert data["state"] == "completed" and describe(data) == "mismatch: expected a text artifact"
    print(f"desk-5 completed with data: {describe(data)}")


def main():
    reader, writer = mp.Pipe(duplex=False)
    server = mp.Process(target=serve, args=(writer,), daemon=True)
    server.start()
    writer.close()
    try:
        if not reader.poll(5):
            raise RuntimeError("The local agent did not start.")
        exercise(reader.recv())
    finally:
        reader.close()
        server.terminate()
        server.join()


if __name__ == "__main__":
    main()
