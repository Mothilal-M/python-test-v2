from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from threading import RLock
import os
import re
import time
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

VALID_STATUSES = {"pending", "in-progress", "completed"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DEFAULT_PORT = 8080


class User(BaseModel):
    id: int
    name: str
    email: str
    role: str


class Task(BaseModel):
    id: int
    title: str
    status: str
    userId: int


class UsersResponse(BaseModel):
    users: List[User]
    count: int


class TasksResponse(BaseModel):
    tasks: List[Task]
    count: int


class UsersStats(BaseModel):
    total: int


class TasksStats(BaseModel):
    total: int
    pending: int
    inProgress: int
    completed: int


class StatsResponse(BaseModel):
    users: UsersStats
    tasks: TasksStats


class HealthResponse(BaseModel):
    status: str
    message: str


class CreateUserRequest(BaseModel):
    name: str
    email: str
    role: str


class CreateTaskRequest(BaseModel):
    title: str
    status: str
    userId: int


class UpdateTaskRequest(BaseModel):
    title: Optional[str] = None
    status: Optional[str] = None
    userId: Optional[int] = None


class DataStore:
    def __init__(self) -> None:
        self._lock = RLock()
        self._users: List[User] = [
            User(id=1, name="John Doe", email="john@example.com", role="developer"),
            User(id=2, name="Jane Smith", email="jane@example.com", role="designer"),
            User(id=3, name="Bob Johnson", email="bob@example.com", role="manager"),
        ]
        self._tasks: List[Task] = [
            Task(id=1, title="Implement authentication", status="pending", userId=1),
            Task(id=2, title="Design user interface", status="in-progress", userId=2),
            Task(id=3, title="Review code changes", status="completed", userId=3),
        ]

    def get_users(self) -> List[User]:
        with self._lock:
            return list(self._users)

    def get_user_by_id(self, user_id: int) -> Optional[User]:
        with self._lock:
            for user in self._users:
                if user.id == user_id:
                    return user
        return None

    def get_tasks(self, status: str = "", user_id: str = "") -> List[Task]:
        with self._lock:
            filtered: List[Task] = []
            for task in self._tasks:
                match_status = not status or task.status == status
                match_user_id = True
                if user_id:
                    try:
                        uid = int(user_id)
                        match_user_id = task.userId == uid
                    except ValueError:
                        match_user_id = False
                if match_status and match_user_id:
                    filtered.append(task)
            return filtered

    def create_user(self, name: str, email: str, role: str) -> User:
        with self._lock:
            new_id = max((u.id for u in self._users), default=0) + 1
            user = User(id=new_id, name=name, email=email, role=role)
            self._users.append(user)
            return user

    def create_task(self, title: str, status: str, user_id: int) -> Task:
        with self._lock:
            new_id = max((t.id for t in self._tasks), default=0) + 1
            task = Task(id=new_id, title=title, status=status, userId=user_id)
            self._tasks.append(task)
            return task

    def update_task(self, task_id: int, title: Optional[str] = None,
                    status: Optional[str] = None, user_id: Optional[int] = None) -> Optional[Task]:
        with self._lock:
            for task in self._tasks:
                if task.id == task_id:
                    if title is not None:
                        task.title = title
                    if status is not None:
                        task.status = status
                    if user_id is not None:
                        task.userId = user_id
                    return task
            return None

    def get_stats(self) -> StatsResponse:
        with self._lock:
            users_total = len(self._users)
            tasks_total = len(self._tasks)
            pending = in_progress = completed = 0
            for task in self._tasks:
                if task.status == "pending":
                    pending += 1
                elif task.status == "in-progress":
                    in_progress += 1
                elif task.status == "completed":
                    completed += 1

            return StatsResponse(
                users=UsersStats(total=users_total),
                tasks=TasksStats(
                    total=tasks_total,
                    pending=pending,
                    inProgress=in_progress,
                    completed=completed,
                ),
            )


store = DataStore()
app = FastAPI(title="Python Backend Test Project")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next) -> Response:
    start = time.time()
    response = await call_next(request)
    duration_ms = (time.time() - start) * 1000
    logger.info(
        "%s %s → %d (%.1fms)",
        request.method, request.url.path, response.status_code, duration_ms,
    )
    return response


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", message="Python backend is running")


@app.get("/api/users", response_model=UsersResponse)
async def get_users() -> UsersResponse:
    users = store.get_users()
    return UsersResponse(users=users, count=len(users))


@app.get("/api/users/{user_id}", response_model=User)
async def get_user_by_id(user_id: int) -> User:
    user = store.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@app.get("/api/tasks", response_model=TasksResponse)
async def get_tasks(status: str = "", userId: str = "") -> TasksResponse:  # noqa: N803
    tasks = store.get_tasks(status=status, user_id=userId)
    return TasksResponse(tasks=tasks, count=len(tasks))


@app.get("/api/stats", response_model=StatsResponse)
async def get_stats() -> StatsResponse:
    return store.get_stats()


@app.post("/api/users", response_model=User, status_code=201)
async def create_user(body: CreateUserRequest) -> User:
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Name is required")
    if not body.email.strip():
        raise HTTPException(status_code=400, detail="Email is required")
    if not body.role.strip():
        raise HTTPException(status_code=400, detail="Role is required")
    if not EMAIL_RE.match(body.email):
        raise HTTPException(status_code=400, detail="Invalid email format")
    return store.create_user(body.name.strip(), body.email.strip(), body.role.strip())


@app.post("/api/tasks", response_model=Task, status_code=201)
async def create_task(body: CreateTaskRequest) -> Task:
    if not body.title.strip():
        raise HTTPException(status_code=400, detail="Title is required")
    if body.status not in VALID_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {', '.join(sorted(VALID_STATUSES))}",
        )
    if store.get_user_by_id(body.userId) is None:
        raise HTTPException(status_code=400, detail="User not found")
    return store.create_task(body.title.strip(), body.status, body.userId)


@app.put("/api/tasks/{task_id}", response_model=Task)
async def update_task(task_id: int, body: UpdateTaskRequest) -> Task:
    if body.status is not None and body.status not in VALID_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {', '.join(sorted(VALID_STATUSES))}",
        )
    if body.userId is not None and store.get_user_by_id(body.userId) is None:
        raise HTTPException(status_code=400, detail="User not found")
    updated = store.update_task(task_id, title=body.title, status=body.status, user_id=body.userId)
    if updated is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


def get_port() -> int:
    port_str = os.getenv("PORT", str(DEFAULT_PORT))
    try:
        return int(port_str)
    except ValueError:
        return DEFAULT_PORT


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=get_port(), reload=False)
