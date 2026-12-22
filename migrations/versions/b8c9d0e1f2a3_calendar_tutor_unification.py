"""Объединение кабинета репетитора с календарём (дельта).

Единый источник истины для занятий/посещаемости/ДЗ — calendar_*.
TutorLesson/TutorAttendance/TutorHomework переносятся в calendar и удаляются.
TutorPayment/TutorPackage/TutorSettings не меняются.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-22 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    uid = postgresql.UUID(as_uuid=True)
    now = sa.text("now()")

    # 1) calendar_events: lesson fields
    op.add_column("calendar_events", sa.Column("lesson_type", sa.String(length=24), nullable=True))
    op.add_column("calendar_events", sa.Column("lesson_status", sa.String(length=32), nullable=True))
    op.add_column("calendar_events", sa.Column("duration_minutes", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_calendar_events_lesson_type",
        "calendar_events",
        "lesson_type IN ('репетиторское', 'нерепетиторское')",
    )
    op.create_check_constraint(
        "ck_calendar_events_lesson_status",
        "calendar_events",
        "lesson_status IN ('запланировано', 'проведено', 'отменено', 'неявка_поздняя_отмена')",
    )
    op.create_check_constraint(
        "ck_calendar_events_duration_positive",
        "calendar_events",
        "duration_minutes IS NULL OR duration_minutes > 0",
    )
    op.create_index(
        "ix_calendar_events_teacher_lesson",
        "calendar_events",
        ["created_by", "event_type", "lesson_type", "starts_at"],
    )

    # 2) calendar_event_overrides: lesson override fields
    op.add_column("calendar_event_overrides", sa.Column("lesson_type", sa.String(length=24), nullable=True))
    op.add_column("calendar_event_overrides", sa.Column("lesson_status", sa.String(length=32), nullable=True))
    op.add_column("calendar_event_overrides", sa.Column("duration_minutes", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_calendar_event_overrides_lesson_type",
        "calendar_event_overrides",
        "lesson_type IN ('репетиторское', 'нерепетиторское')",
    )
    op.create_check_constraint(
        "ck_calendar_event_overrides_lesson_status",
        "calendar_event_overrides",
        "lesson_status IN ('запланировано', 'проведено', 'отменено', 'неявка_поздняя_отмена')",
    )
    op.create_check_constraint(
        "ck_calendar_event_overrides_duration_positive",
        "calendar_event_overrides",
        "duration_minutes IS NULL OR duration_minutes > 0",
    )

    # 3) calendar_lesson_records: extend attendance domain + comment + default
    op.execute("ALTER TABLE calendar_lesson_records DROP CONSTRAINT IF EXISTS ck_calendar_lesson_record_attendance")
    op.create_check_constraint(
        "ck_calendar_lesson_record_attendance",
        "calendar_lesson_records",
        "attendance IN ('present', 'absent', 'late', 'excused', 'sick', 'not_marked')",
    )
    op.add_column("calendar_lesson_records", sa.Column("comment", sa.Text(), nullable=True))
    op.alter_column(
        "calendar_lesson_records",
        "attendance",
        existing_type=sa.String(length=16),
        server_default="not_marked",
        existing_nullable=False,
    )

    # 4) calendar_homework: tutor-compatible fields
    op.add_column(
        "calendar_homework",
        sa.Column("teacher_id", uid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("calendar_homework", sa.Column("text", sa.Text(), nullable=True))
    op.add_column("calendar_homework", sa.Column("due_at", sa.DateTime(), nullable=True))
    op.add_column(
        "calendar_homework",
        sa.Column("status", sa.String(length=16), server_default="задано", nullable=False),
    )
    op.create_check_constraint(
        "ck_calendar_homework_status",
        "calendar_homework",
        "status IN ('задано', 'сдано', 'проверено')",
    )
    op.create_index("ix_calendar_homework_teacher_due_at", "calendar_homework", ["teacher_id", "due_at"])
    op.create_index("ix_calendar_homework_teacher_id", "calendar_homework", ["teacher_id"])
    op.execute(
        """
        UPDATE calendar_homework h
        SET teacher_id = e.created_by
        FROM calendar_events e
        WHERE h.event_id = e.id AND h.teacher_id IS NULL
        """
    )

    # 5) media_assets: add calendar_homework_id
    op.add_column(
        "media_assets",
        sa.Column("calendar_homework_id", sa.Integer(), sa.ForeignKey("calendar_homework.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_media_assets_calendar_homework_id", "media_assets", ["calendar_homework_id"])

    # 6) Data migration tutor_lessons -> calendar_events (row-by-row, safe mapping)
    op.execute("CREATE TEMP TABLE IF NOT EXISTS tmp_tutor_lesson_map (tutor_lesson_id uuid PRIMARY KEY, calendar_event_id integer NOT NULL)")
    op.execute("TRUNCATE tmp_tutor_lesson_map")
    op.execute(
        """
        DO $$
        DECLARE r record; new_id integer;
        BEGIN
            FOR r IN SELECT * FROM tutor_lessons ORDER BY created_at, id LOOP
                INSERT INTO calendar_events (
                    created_by, group_id, student_id, title, event_type,
                    starts_at, ends_at, comment, color,
                    recurrence_interval, recurrence_unit, recurrence_until, recurrence_count,
                    created_at, lesson_type, lesson_status, duration_minutes
                ) VALUES (
                    r.teacher_id, r.group_id, r.student_id,
                    COALESCE(NULLIF(r.topic, ''), 'Занятие'), 'Занятие',
                    r.starts_at,
                    CASE WHEN r.duration_minutes IS NOT NULL
                         THEN r.starts_at + (r.duration_minutes * interval '1 minute')
                         ELSE NULL END,
                    r.comment, 'blue',
                    NULL, NULL, NULL, NULL,
                    COALESCE(r.created_at, now()),
                    r.lesson_type, r.status, r.duration_minutes
                ) RETURNING id INTO new_id;
                INSERT INTO tmp_tutor_lesson_map (tutor_lesson_id, calendar_event_id)
                VALUES (r.id, new_id)
                ON CONFLICT (tutor_lesson_id) DO NOTHING;
            END LOOP;
        END $$;
        """
    )

    # 7) tutor_attendance -> calendar_lesson_records
    op.execute(
        """
        INSERT INTO calendar_lesson_records (
            id, calendar_event_id, occurrence_start, student_id, teacher_id,
            attendance, grade, created_at, updated_at, comment
        )
        SELECT
            ta.id,
            m.calendar_event_id,
            e.starts_at,
            ta.student_id,
            ta.teacher_id,
            CASE ta.attendance
                WHEN 'был' THEN 'present'
                WHEN 'не был' THEN 'absent'
                WHEN 'предупредил_уважительная_причина' THEN 'excused'
                WHEN 'болеет' THEN 'sick'
                WHEN 'не отмечен' THEN 'not_marked'
                ELSE 'not_marked'
            END,
            NULL,
            COALESCE(ta.created_at, now()),
            COALESCE(ta.updated_at, now()),
            ta.comment
        FROM tutor_attendance ta
        JOIN tmp_tutor_lesson_map m ON m.tutor_lesson_id = ta.lesson_id
        JOIN calendar_events e ON e.id = m.calendar_event_id
        WHERE ta.student_id IS NOT NULL
        ON CONFLICT (calendar_event_id, occurrence_start, student_id)
        DO UPDATE SET
            attendance = EXCLUDED.attendance,
            comment = COALESCE(EXCLUDED.comment, calendar_lesson_records.comment),
            teacher_id = EXCLUDED.teacher_id,
            updated_at = EXCLUDED.updated_at
        """
    )

    # 8) tutor_homework -> calendar_homework
    op.execute("CREATE TEMP TABLE IF NOT EXISTS tmp_tutor_homework_map (tutor_homework_id uuid PRIMARY KEY, calendar_homework_id integer NOT NULL)")
    op.execute("TRUNCATE tmp_tutor_homework_map")
    # 8a) homework linked to lesson
    op.execute(
        """
        DO $$
        DECLARE r record; ev_event_id integer; ev_occ timestamp; hw_id integer;
        BEGIN
            FOR r IN SELECT * FROM tutor_homework WHERE lesson_id IS NOT NULL ORDER BY created_at, id LOOP
                SELECT m.calendar_event_id, e.starts_at
                INTO ev_event_id, ev_occ
                FROM tmp_tutor_lesson_map m
                JOIN calendar_events e ON e.id = m.calendar_event_id
                WHERE m.tutor_lesson_id = r.lesson_id;

                IF ev_event_id IS NULL THEN
                    ev_occ := COALESCE(r.due_at, r.created_at, now());
                    INSERT INTO calendar_events (
                        created_by, group_id, student_id, title, event_type,
                        starts_at, ends_at, comment, color, created_at,
                        lesson_type, lesson_status, duration_minutes
                    ) VALUES (
                        r.teacher_id, r.group_id, r.student_id,
                        'Домашнее задание', 'Домашнее задание',
                        ev_occ, ev_occ, r.comment, 'blue', COALESCE(r.created_at, now()),
                        NULL, NULL, NULL
                    ) RETURNING id INTO ev_event_id;
                END IF;

                INSERT INTO calendar_homework (
                    event_id, occurrence_start, assignment_id, variant_id, title, comment,
                    sort_order, created_at, teacher_id, text, due_at, status
                ) VALUES (
                    ev_event_id, ev_occ, r.assignment_id, NULL,
                    LEFT(r.text, 200), r.comment, 0,
                    COALESCE(r.created_at, now()), r.teacher_id, r.text, r.due_at,
                    COALESCE(r.status, 'задано')
                ) RETURNING id INTO hw_id;

                INSERT INTO tmp_tutor_homework_map (tutor_homework_id, calendar_homework_id)
                VALUES (r.id, hw_id)
                ON CONFLICT (tutor_homework_id) DO NOTHING;
            END LOOP;
        END $$;
        """
    )
    # 8b) homework without lesson -> container event
    op.execute(
        """
        DO $$
        DECLARE r record; ev_id integer; hw_id integer; occ timestamp;
        BEGIN
            FOR r IN SELECT * FROM tutor_homework WHERE lesson_id IS NULL ORDER BY created_at, id LOOP
                occ := COALESCE(r.due_at, r.created_at, now());
                INSERT INTO calendar_events (
                    created_by, group_id, student_id, title, event_type,
                    starts_at, ends_at, comment, color, created_at,
                    lesson_type, lesson_status, duration_minutes
                ) VALUES (
                    r.teacher_id, r.group_id, r.student_id,
                    'Домашнее задание', 'Домашнее задание',
                    occ, occ, r.comment, 'blue', COALESCE(r.created_at, now()),
                    NULL, NULL, NULL
                ) RETURNING id INTO ev_id;

                INSERT INTO calendar_homework (
                    event_id, occurrence_start, assignment_id, variant_id, title, comment,
                    sort_order, created_at, teacher_id, text, due_at, status
                ) VALUES (
                    ev_id, occ, r.assignment_id, NULL,
                    LEFT(r.text, 200), r.comment, 0,
                    COALESCE(r.created_at, now()), r.teacher_id, r.text, r.due_at,
                    COALESCE(r.status, 'задано')
                ) RETURNING id INTO hw_id;

                INSERT INTO tmp_tutor_homework_map (tutor_homework_id, calendar_homework_id)
                VALUES (r.id, hw_id)
                ON CONFLICT (tutor_homework_id) DO NOTHING;
            END LOOP;
        END $$;
        """
    )

    # 9) media_assets: move tutor_homework_id -> calendar_homework_id, then drop old column
    # scope был String(16) (e1f2a3b4c5d6), а 'calendar_homework' = 17 символов.
    op.alter_column(
        "media_assets",
        "scope",
        existing_type=sa.String(length=16),
        type_=sa.String(length=32),
        existing_nullable=False,
    )
    op.execute(
        """
        UPDATE media_assets m
        SET calendar_homework_id = map.calendar_homework_id,
            scope = 'calendar_homework'
        FROM tmp_tutor_homework_map map
        WHERE m.tutor_homework_id = map.tutor_homework_id
        """
    )
    op.execute("ALTER TABLE media_assets DROP CONSTRAINT IF EXISTS media_assets_tutor_homework_id_fkey")
    op.execute("DROP INDEX IF EXISTS ix_media_assets_tutor_homework_id")
    op.drop_column("media_assets", "tutor_homework_id")

    # 10) Drop legacy tutor tables
    op.execute("DROP TABLE IF EXISTS tutor_attendance CASCADE")
    op.execute("DROP TABLE IF EXISTS tutor_homework CASCADE")
    op.execute("DROP TABLE IF EXISTS tutor_lessons CASCADE")

    op.execute("DROP TABLE IF EXISTS tmp_tutor_lesson_map")
    op.execute("DROP TABLE IF EXISTS tmp_tutor_homework_map")


def downgrade() -> None:
    # Best-effort structural downgrade. Data backfill is partial; rely on backup for full restore.
    uid = postgresql.UUID(as_uuid=True)
    now = sa.text("now()")

    op.create_table(
        "tutor_lessons",
        sa.Column("id", uid, primary_key=True),
        sa.Column("teacher_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("group_id", sa.Integer(), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=True),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("lesson_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("topic", sa.String(length=255), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.CheckConstraint("(student_id IS NULL) <> (group_id IS NULL)", name="ck_tutor_lessons_single_target"),
    )
    op.create_index("ix_tutor_lessons_teacher_id", "tutor_lessons", ["teacher_id"])

    op.create_table(
        "tutor_attendance",
        sa.Column("id", uid, primary_key=True),
        sa.Column("teacher_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lesson_id", uid, sa.ForeignKey("tutor_lessons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", uid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("attendance", sa.String(length=40), nullable=False, server_default="не отмечен"),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
        sa.UniqueConstraint("lesson_id", "student_id", name="uq_tutor_attendance_lesson_student"),
    )
    op.create_index("ix_tutor_attendance_teacher_id", "tutor_attendance", ["teacher_id"])
    op.create_index("ix_tutor_attendance_lesson_id", "tutor_attendance", ["lesson_id"])

    op.create_table(
        "tutor_homework",
        sa.Column("id", uid, primary_key=True),
        sa.Column("teacher_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("group_id", sa.Integer(), sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=True),
        sa.Column("lesson_id", uid, sa.ForeignKey("tutor_lessons.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assignment_id", sa.Integer(), sa.ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="задано"),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=now, nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=now, nullable=False),
    )
    op.create_index("ix_tutor_homework_teacher_id", "tutor_homework", ["teacher_id"])

    op.add_column(
        "media_assets",
        sa.Column("tutor_homework_id", uid, sa.ForeignKey("tutor_homework.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_media_assets_tutor_homework_id", "media_assets", ["tutor_homework_id"])

    op.execute(
        """
        INSERT INTO tutor_lessons (id, teacher_id, student_id, group_id, starts_at, duration_minutes, lesson_type, status, topic, comment, created_at, updated_at)
        SELECT
            gen_random_uuid(),
            e.created_by,
            e.student_id,
            e.group_id,
            e.starts_at,
            COALESCE(e.duration_minutes, 60),
            COALESCE(e.lesson_type, 'репетиторское'),
            COALESCE(e.lesson_status, 'запланировано'),
            NULLIF(e.title, 'Занятие'),
            e.comment,
            COALESCE(e.created_at, now()),
            COALESCE(e.created_at, now())
        FROM calendar_events e
        WHERE e.event_type = 'Занятие' AND e.recurrence_unit IS NULL
        """
    )

    # Best-effort: вернуть scope для вложений, которые относились к calendar homework.
    op.execute(
        """
        UPDATE media_assets
        SET scope = 'tutor_homework'
        WHERE calendar_homework_id IS NOT NULL
          AND scope = 'calendar_homework'
        """
    )
    op.execute("ALTER TABLE media_assets DROP CONSTRAINT IF EXISTS media_assets_calendar_homework_id_fkey")
    op.execute("DROP INDEX IF EXISTS ix_media_assets_calendar_homework_id")
    op.drop_column("media_assets", "calendar_homework_id")

    op.drop_index("ix_calendar_homework_teacher_id", table_name="calendar_homework")
    op.drop_index("ix_calendar_homework_teacher_due_at", table_name="calendar_homework")
    op.drop_constraint("ck_calendar_homework_status", "calendar_homework", type_="check")
    op.drop_column("calendar_homework", "status")
    op.drop_column("calendar_homework", "due_at")
    op.drop_column("calendar_homework", "text")
    op.drop_column("calendar_homework", "teacher_id")

    op.alter_column(
        "calendar_lesson_records",
        "attendance",
        existing_type=sa.String(length=16),
        server_default="present",
        existing_nullable=False,
    )
    op.drop_column("calendar_lesson_records", "comment")
    op.execute("ALTER TABLE calendar_lesson_records DROP CONSTRAINT IF EXISTS ck_calendar_lesson_record_attendance")
    op.create_check_constraint(
        "ck_calendar_lesson_record_attendance",
        "calendar_lesson_records",
        "attendance IN ('present', 'absent', 'late', 'excused')",
    )

    op.drop_constraint("ck_calendar_event_overrides_duration_positive", "calendar_event_overrides", type_="check")
    op.drop_constraint("ck_calendar_event_overrides_lesson_status", "calendar_event_overrides", type_="check")
    op.drop_constraint("ck_calendar_event_overrides_lesson_type", "calendar_event_overrides", type_="check")
    op.drop_column("calendar_event_overrides", "duration_minutes")
    op.drop_column("calendar_event_overrides", "lesson_status")
    op.drop_column("calendar_event_overrides", "lesson_type")

    op.drop_index("ix_calendar_events_teacher_lesson", table_name="calendar_events")
    op.drop_constraint("ck_calendar_events_duration_positive", "calendar_events", type_="check")
    op.drop_constraint("ck_calendar_events_lesson_status", "calendar_events", type_="check")
    op.drop_constraint("ck_calendar_events_lesson_type", "calendar_events", type_="check")
    op.drop_column("calendar_events", "duration_minutes")
    op.drop_column("calendar_events", "lesson_status")
    op.drop_column("calendar_events", "lesson_type")
