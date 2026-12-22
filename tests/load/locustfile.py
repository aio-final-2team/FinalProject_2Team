"""#560: seed-account load scenarios. Never embeds credentials."""

import os
from datetime import datetime
from uuid import uuid4

from locust import HttpUser, between, task

API = "/api/v1"


class SeedUser(HttpUser):
    abstract = True
    wait_time = between(1, 3)
    role = ""

    def on_start(self):
        login_id = os.environ[f"LOAD_{self.role}_LOGIN"]
        password = os.environ[f"LOAD_{self.role}_PASSWORD"]
        with self.client.post(f"{API}/auth/login", json={"login_id": login_id, "password": password},
                              name="로그인", catch_response=True) as response:
            if response.status_code != 200 or not response.json().get("access_token"):
                response.failure(f"{self.role} seed login failed: HTTP {response.status_code}")
                self.stop()
                return
            self.client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


class Parent(SeedUser):
    role = "PARENT"
    weight = 58

    @task(3)
    def home(self):
        self.client.get(f"{API}/me", name="학부모 홈")

    @task(3)
    def notes(self):
        self.client.get(f"{API}/daily-notes", params={"date": datetime.now().date().isoformat()},
                        name="알림장 목록")

    @task(1)
    def request_and_stream(self):
        # Writes are opt-in because a real worker may call an external model.
        if os.getenv("LOAD_ALLOW_WRITES") != "1":
            self.client.get(f"{API}/requests", name="내 요청")
            return
        child_id = os.environ["LOAD_CHILD_ID"]
        with self.client.post(f"{API}/requests", json={"client_request_id": str(uuid4()),
                              "type": "inquiry", "body": "오늘 안내 확인 부탁드립니다.", "child_id": child_id},
                              name="요청 보내기", catch_response=True) as response:
            if response.status_code != 202:
                response.failure(f"HTTP {response.status_code}")
                return
            stream_url = response.json().get("request", {}).get("stream_url")
        if stream_url:
            # Do not keep an SSE connection open indefinitely in a load task.
            response = self.client.get(stream_url, name="요청 SSE",
                                       stream=True, timeout=3)
            response.close()


class Teacher(SeedUser):
    role = "TEACHER"
    weight = 6

    @task(3)
    def roster(self):
        self.client.get(f"{API}/classrooms/{os.environ['LOAD_CLASSROOM_ID']}/children", name="반 명단")

    @task(3)
    def notes(self):
        self.client.get(f"{API}/daily-notes", params={"date": datetime.now().date().isoformat(),
                                                     "classroom_id": os.environ["LOAD_CLASSROOM_ID"]},
                        name="알림장 목록")

    @task(3)
    def inbox(self):
        self.client.get(f"{API}/cards", name="받은함")

    @task(1)
    def draft(self):
        if os.getenv("LOAD_ALLOW_WRITES") != "1":
            return
        self.client.post(f"{API}/daily-notes/drafts", json={"classroom_id": os.environ["LOAD_CLASSROOM_ID"],
                         "note_date": datetime.now().date().isoformat(), "activities": "그림책 읽기",
                         "supplies": ""}, name="알림장 초안")


class Director(SeedUser):
    role = "DIRECTOR"
    weight = 1

    @task(2)
    def overview(self):
        self.client.get(f"{API}/overview", name="원장 현황")

    @task(1)
    def inbox(self):
        self.client.get(f"{API}/cards", name="받은함")


