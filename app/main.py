import os
import time
import psycopg2
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

app = FastAPI()

PRIMARY_DSN = os.getenv("PRIMARY_DSN", "postgresql://app:app@pg-primary:5432/notes_db")
REPLICA_DSN = os.getenv("REPLICA_DSN", "postgresql://app:app@pg-replica:5432/notes_db")


def get_conn(dsn: str):
    return psycopg2.connect(dsn, connect_timeout=3)


class NoteIn(BaseModel):
    text: str


@app.get("/", response_class=HTMLResponse)
def index():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <title>Lab 3 — PG Replication</title>
        <style>
            body { font-family: sans-serif; max-width: 720px; margin: 40px auto; padding: 0 16px; }
            button { padding: 8px 14px; margin: 4px 4px 4px 0; cursor: pointer; }
            input { padding: 8px; width: 300px; }
            #status { margin: 12px 0; padding: 10px; background: #f4f4f4; border-radius: 6px; }
            ul { padding-left: 20px; }
        </style>
    </head>
    <body>
        <h2>Заметки (Primary = Write, Replica = Read)</h2>
        <div>
            <input id="noteText" type="text" placeholder="Текст заметки..." value="Тестовая заметка" />
            <button onclick="createNote()">Создать запись</button>
            <button onclick="loadBurst()">Налить нагрузку (1000 записей)</button>
            <button onclick="fetchNotes()">Обновить список (с реплики)</button>
        </div>
        <div id="status">Готов к работе</div>
        <h3>Записи (всего на реплике: <span id="total">0</span>, последние 20):</h3>
        <ul id="list"></ul>

        <script>
            async function createNote() {
                const text = document.getElementById('noteText').value || 'Новая запись';
                const res = await fetch('/notes', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({text})
                });
                const data = await res.json();
                document.getElementById('status').innerText = res.ok
                    ? `Записано в primary (id=${data.id})`
                    : `Ошибка записи: ${data.detail}`;
                fetchNotes();
            }

            async function loadBurst() {
                document.getElementById('status').innerText = 'Наливаем 1000 записей в primary...';
                const res = await fetch('/load?count=1000', { method: 'POST' });
                const data = await res.json();
                if (res.ok) {
                    document.getElementById('status').innerText =
                        `Залито ${data.inserted} записей за ${data.elapsed_sec}с. ` +
                        `Сразу после записи -> Primary: ${data.primary_count}, Replica: ${data.replica_count}`;
                } else {
                    document.getElementById('status').innerText = `Ошибка: ${data.detail}`;
                }
                fetchNotes();
            }

            async function fetchNotes() {
                const res = await fetch('/notes');
                const data = await res.json();
                if (!res.ok) {
                    document.getElementById('status').innerText = `Ошибка чтения с реплики: ${data.detail}`;
                    return;
                }
                document.getElementById('total').innerText = data.total;
                const list = document.getElementById('list');
                list.innerHTML = '';
                data.items.forEach(item => {
                    const li = document.createElement('li');
                    li.textContent = `#${item.id}: ${item.text} (${item.created_at})`;
                    list.appendChild(li);
                });
            }

            fetchNotes();
        </script>
    </body>
    </html>
    """


@app.post("/notes")
def create_note(note: NoteIn):
    try:
        with get_conn(PRIMARY_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO notes (text) VALUES (%s) RETURNING id;", (note.text,))
                note_id = cur.fetchone()[0]
        return {"id": note_id}
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.post("/load")
def load_notes(count: int = 1000):
    t0 = time.time()
    try:
        with get_conn(PRIMARY_DSN) as conn:
            with conn.cursor() as cur:
                for i in range(count):
                    cur.execute("INSERT INTO notes (text) VALUES (%s);", (f"Load note #{i+1}",))
                cur.execute("SELECT COUNT(*) FROM notes;")
                primary_count = cur.fetchone()[0]
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Primary error: {e}")

    try:
        with get_conn(REPLICA_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM notes;")
                replica_count = cur.fetchone()[0]
    except Exception:
        replica_count = "unavailable"

    return {
        "inserted": count,
        "elapsed_sec": round(time.time() - t0, 3),
        "primary_count": primary_count,
        "replica_count": replica_count,
    }


@app.get("/notes")
def list_notes():
    try:
        with get_conn(REPLICA_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM notes;")
                total = cur.fetchone()[0]
                cur.execute("SELECT id, text, created_at FROM notes ORDER BY id DESC LIMIT 20;")
                rows = cur.fetchall()
        return {
            "total": total,
            "items": [{"id": r[0], "text": r[1], "created_at": r[2].isoformat()} for r in rows],
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))
