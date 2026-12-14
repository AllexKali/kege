"""Индивидуальный журнал и неизменяемые отчёты родителю."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c2d3e4f5a6b7"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None

def upgrade() -> None:
    uid = postgresql.UUID(as_uuid=True)
    op.create_table("teacher_grade_scales",
        sa.Column("id", uid, primary_key=True), sa.Column("teacher_id", uid, nullable=False),
        sa.Column("min_value", sa.Integer(), server_default="1", nullable=False),
        sa.Column("max_value", sa.Integer(), server_default="5", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("teacher_id"))
    op.create_table("calendar_lesson_records",
        sa.Column("id", uid, primary_key=True), sa.Column("calendar_event_id", sa.Integer(), nullable=False),
        sa.Column("occurrence_start", sa.DateTime(), nullable=False), sa.Column("student_id", uid, nullable=False),
        sa.Column("teacher_id", uid, nullable=False), sa.Column("attendance", sa.String(16), server_default="present", nullable=False),
        sa.Column("grade", sa.Integer()), sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["calendar_event_id"], ["calendar_events.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("calendar_event_id", "occurrence_start", "student_id",
                            name="uq_calendar_lesson_record_occurrence_student"),
        sa.CheckConstraint("attendance IN ('present','absent','late','excused')",
                           name="ck_calendar_lesson_record_attendance"))
    op.create_index("ix_calendar_lesson_records_calendar_event_id", "calendar_lesson_records", ["calendar_event_id"])
    op.create_index("ix_calendar_lesson_records_student_id", "calendar_lesson_records", ["student_id"])
    op.create_table("parent_messages",
        sa.Column("id", uid, primary_key=True), sa.Column("student_id", uid, nullable=False),
        sa.Column("teacher_id", uid, nullable=False), sa.Column("content", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("teacher_id", "student_id", name="uq_parent_message_teacher_student"))
    op.create_index("ix_parent_messages_student_id", "parent_messages", ["student_id"])
    op.create_table("student_reports",
        sa.Column("id", uid, primary_key=True), sa.Column("student_id", uid, nullable=False),
        sa.Column("created_by_id", uid, nullable=False), sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False), sa.Column("sections_visibility", postgresql.JSONB(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False), sa.Column("expires_at", sa.DateTime()),
        sa.Column("revoked_at", sa.DateTime()), sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("token_hash"))
    op.create_index("ix_student_reports_student_id", "student_reports", ["student_id"])
    op.create_index("ix_student_reports_created_by_id", "student_reports", ["created_by_id"])
    op.create_index("ix_student_reports_token_hash", "student_reports", ["token_hash"])
    op.create_table("student_report_snapshots",
        sa.Column("report_id", uid, primary_key=True), sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False), sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["student_reports.id"], ondelete="RESTRICT"))
    op.execute("""
      CREATE FUNCTION deny_student_report_snapshot_mutation() RETURNS trigger AS $$
      BEGIN RAISE EXCEPTION 'student report snapshots are immutable'; END;
      $$ LANGUAGE plpgsql
    """)
    op.execute("""
      CREATE TRIGGER student_report_snapshots_immutable
      BEFORE UPDATE OR DELETE ON student_report_snapshots
      FOR EACH ROW EXECUTE FUNCTION deny_student_report_snapshot_mutation()
    """)

def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS student_report_snapshots_immutable ON student_report_snapshots")
    op.execute("DROP FUNCTION IF EXISTS deny_student_report_snapshot_mutation()")
    op.drop_table("student_report_snapshots")
    op.drop_index("ix_student_reports_token_hash", table_name="student_reports")
    op.drop_index("ix_student_reports_created_by_id", table_name="student_reports")
    op.drop_index("ix_student_reports_student_id", table_name="student_reports")
    op.drop_table("student_reports")
    op.drop_index("ix_parent_messages_student_id", table_name="parent_messages")
    op.drop_table("parent_messages")
    op.drop_index("ix_calendar_lesson_records_student_id", table_name="calendar_lesson_records")
    op.drop_index("ix_calendar_lesson_records_calendar_event_id", table_name="calendar_lesson_records")
    op.drop_table("calendar_lesson_records")
    op.drop_table("teacher_grade_scales")
