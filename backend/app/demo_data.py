"""Демо-очереди для показа преподавательского и студенческого сценариев."""

from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Answer,
    Attempt,
    DemoSeed,
    Discipline,
    EntryStatus,
    Lab,
    LabTest,
    Question,
    Queue,
    QueueEntry,
    QueueStatus,
    User,
    UserRole,
)
from app.services.grading import grade

DEMO_SCENARIOS = "projector-and-lab-tests-v1"
DEMO_AUTOMATION = "demo-queue-automation-v1"
PROJECTOR_DISCIPLINE = "Демо · Объектно-ориентированное программирование"
PRACTICE_DISCIPLINE = "Демо · Базы данных"

STUDENT_NAMES = (
    "Кирилл Алексеев",
    "Виктория Белова",
    "Никита Воронов",
    "Анна Громова",
    "Артём Данилов",
    "Елизавета Егорова",
    "Илья Жуков",
    "Мария Зайцева",
    "Александр Ильин",
    "Софья Крылова",
    "Максим Лебедев",
    "Ольга Макарова",
    "Даниил Николаев",
    "Полина Орлова",
    "Михаил Павлов",
    "Дарья Романова",
    "Андрей Смирнов",
    "Алина Тихонова",
    "Павел Уваров",
    "Ксения Фёдорова",
    "Роман Харитонов",
    "Екатерина Цветкова",
    "Владимир Чернов",
    "Вероника Широкова",
    "Глеб Абрамов",
    "Валерия Андреева",
    "Алексей Баранов",
    "Наталья Борисова",
    "Денис Васильев",
    "Арина Волкова",
)
RESERVE_NAMES = (
    "Степан Захаров",
    "Лидия Иванова",
    "Ярослав Козлов",
    "Нина Кузнецова",
    "Антон Лазарев",
    "Вера Миронова",
    "Матвей Нестеров",
    "Юлия Осипова",
    "Тимур Петров",
    "Лариса Рябова",
    "Вадим Соколов",
    "Алёна Филиппова",
)


def _fixture_student(index: int, name: str) -> User:
    # Логин без email нельзя занять через публичную форму, а вход отключён.
    return User(
        email=f"demo-fixture-{index:02}",
        full_name=name,
        group="Демо",
        role=UserRole.student,
        password_hash="!",
        demo_fixture=True,
    )


async def configure_demo_automation(db: AsyncSession, teacher: User) -> None:
    """Помечает записи из первого набора, не меняя их состояние и результаты."""
    if await db.get(DemoSeed, DEMO_AUTOMATION) is not None:
        return
    logins = [f"demo-fixture-{index:02}" for index in range(1, len(STUDENT_NAMES) + 1)]
    students = list(
        await db.scalars(
            select(User).where(
                User.email.in_(logins), User.role == UserRole.student, User.password_hash == "!"
            )
        )
    )
    for student in students:
        student.demo_fixture = True
    ids = [student.id for student in students]
    for title, start, capacity in (
        (PROJECTOR_DISCIPLINE, time(9), 30),
        (PRACTICE_DISCIPLINE, time(10, 45), 3),
    ):
        candidates = list(
            await db.scalars(
                select(Queue)
                .join(Queue.discipline)
                .join(QueueEntry, QueueEntry.queue_id == Queue.id)
                .where(
                    Queue.teacher_id == teacher.id,
                    Discipline.title == title,
                    Queue.starts_at == start,
                    Queue.ends_at == time(18),
                    QueueEntry.student_id.in_(ids),
                )
                .distinct()
            )
        )
        if len(candidates) != 1:
            print(f"Не удалось однозначно определить демо-очередь «{title}»")
            continue
        queue = candidates[0]
        if queue.demo_capacity is None and title == PROJECTOR_DISCIPLINE:
            entries = await db.scalars(
                select(QueueEntry).where(
                    QueueEntry.queue_id == queue.id,
                    QueueEntry.student_id.in_(
                        [student.id for student in students if student.email in logins[:6]]
                    ),
                    QueueEntry.status == EntryStatus.called,
                    ~select(Attempt.id).where(Attempt.entry_id == QueueEntry.id).exists(),
                )
            )
            for entry in entries:
                # У исходных вызовов разница меток ровно 39 минут.
                if entry.called_at and entry.called_at - entry.created_at == timedelta(minutes=39):
                    entry.demo_replay = True
        queue.demo_capacity = capacity

    reserve_start = len(STUDENT_NAMES) + 1
    db.add_all(
        [_fixture_student(i, name) for i, name in enumerate(RESERVE_NAMES, start=reserve_start)]
    )
    db.add(DemoSeed(name=DEMO_AUTOMATION))


def _oop_test(lab: Lab) -> LabTest:
    return LabTest(
        lab=lab,
        title="Наследование: проверка понимания",
        time_limit_min=5,
        questions=[
            Question(
                text="Что делает super() в Python?",
                kind="single",
                options=[
                    "Даёт доступ к методам по порядку разрешения методов",
                    "Создаёт новый класс",
                    "Удаляет объект",
                ],
                correct=0,
            ),
            Question(
                text="Какие из перечисленных понятий относятся к ООП?",
                kind="multi",
                options=["Наследование", "Рекурсия", "Инкапсуляция", "Полиморфизм"],
                correct=[0, 2, 3],
            ),
            Question(
                text="Как называется метод инициализации объекта в Python?",
                kind="text",
                correct=["__init__"],
            ),
        ],
    )


def _sql_test(lab: Lab) -> LabTest:
    return LabTest(
        lab=lab,
        title="SQL: выборка и объединение",
        time_limit_min=5,
        questions=[
            Question(
                text="Какой оператор читает строки из таблицы?",
                kind="single",
                options=["UPDATE", "SELECT", "INSERT", "DELETE"],
                correct=1,
            ),
            Question(
                text="Какие конструкции используют для фильтрации строк или групп?",
                kind="multi",
                options=["WHERE", "ORDER BY", "HAVING", "LIMIT"],
                correct=[0, 2],
            ),
            Question(
                text="Какой JOIN оставляет все строки левой таблицы?",
                kind="single",
                options=["INNER JOIN", "CROSS JOIN", "LEFT JOIN"],
                correct=2,
            ),
            Question(
                text="Какая функция считает число строк в SQL? Укажите только имя.",
                kind="text",
                correct=["COUNT"],
            ),
        ],
    )


async def populate_demo_scenarios(
    db: AsyncSession, teacher: User, demo_student: User, now: datetime
) -> bool:
    """Создаёт набор один раз в той же транзакции, что и метку о загрузке."""
    if await db.get(DemoSeed, DEMO_SCENARIOS) is not None:
        return False

    oop_labs = [
        Lab(number=1, title="Классы и объекты", expected_minutes=10),
        Lab(number=2, title="Наследование", expected_minutes=15),
        Lab(number=3, title="Шаблоны проектирования", expected_minutes=25),
    ]
    sql_lab = Lab(number=1, title="Выборка данных и JOIN", expected_minutes=12)
    oop = Discipline(title=PROJECTOR_DISCIPLINE, labs=oop_labs)
    databases = Discipline(title=PRACTICE_DISCIPLINE, labs=[sql_lab])
    projector = Queue(
        discipline=oop,
        teacher=teacher,
        date=now.date(),
        starts_at=time(9),
        ends_at=time(18),
        demo_capacity=30,
    )
    practice = Queue(
        discipline=databases,
        teacher=teacher,
        date=now.date(),
        starts_at=time(10, 45),
        ends_at=time(18),
        demo_capacity=3,
    )
    past_day = now - timedelta(days=7)
    archive = Queue(
        discipline=oop,
        teacher=teacher,
        date=past_day.date(),
        starts_at=time(9),
        ends_at=time(10, 30),
        status=QueueStatus.closed,
    )
    classmates = [_fixture_student(i, name) for i, name in enumerate(STUDENT_NAMES, start=1)]
    oop_test = _oop_test(oop_labs[1])
    db.add_all([projector, practice, archive, oop_test, _sql_test(sql_lab), *classmates])
    await db.flush()

    for index, student in enumerate(classmates):
        started = index < 6
        labs = [oop_labs[index % len(oop_labs)]]
        if index % 4 == 0:
            labs.append(oop_labs[(index + 1) % len(oop_labs)])
        db.add(
            QueueEntry(
                queue_id=projector.id,
                student=student,
                labs=labs,
                status=EntryStatus.called if started else EntryStatus.waiting,
                created_at=now - timedelta(minutes=45 - index),
                called_at=now - timedelta(minutes=6 - index) if started else None,
                demo_replay=started,
            )
        )

    for index, student in enumerate(classmates[:3], start=1):
        db.add(
            QueueEntry(
                queue_id=practice.id,
                student=student,
                labs=[sql_lab],
                created_at=now - timedelta(minutes=6 - index),
            )
        )

    past_start = datetime.combine(past_day.date(), archive.starts_at, tzinfo=now.tzinfo)
    for index, student in enumerate([demo_student, *classmates[:8]]):
        status = (
            EntryStatus.passed
            if index < 6
            else EntryStatus.failed
            if index < 8
            else EntryStatus.left
        )
        registered = past_start + timedelta(minutes=index * 2)
        called = registered + timedelta(minutes=4 + index)
        finished = called + timedelta(minutes=5 + index)
        entry = QueueEntry(
            queue_id=archive.id,
            student=student,
            labs=[oop_labs[1]],
            status=status,
            created_at=registered,
            called_at=None if status == EntryStatus.left else called,
            finished_at=registered + timedelta(minutes=3)
            if status == EntryStatus.left
            else finished,
        )
        db.add(entry)
        if index in (0, 2, 5, 6):
            await db.flush()
            questions = oop_test.questions
            values = {
                questions[0].id: 0,
                questions[1].id: [0, 2] if index == 6 else [0, 2, 3],
                questions[2].id: "__init__" if index == 0 else "init",
            }
            db.add(
                Attempt(
                    entry_id=entry.id,
                    test=oop_test,
                    started_at=called,
                    finished_at=called + timedelta(minutes=3),
                    score=grade(questions, values),
                    answers=[Answer(question_id=qid, value=value) for qid, value in values.items()],
                )
            )

    db.add(DemoSeed(name=DEMO_SCENARIOS))
    return True
