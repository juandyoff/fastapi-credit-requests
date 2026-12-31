"""credit requests and their audit trail"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE credit_request (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            applicant_dni  varchar(8)     NOT NULL,
            applicant_name varchar(120)   NOT NULL,
            amount         numeric(12, 2) NOT NULL,
            months         integer        NOT NULL,
            annual_rate    numeric(5, 2)  NOT NULL,
            monthly_income numeric(12, 2) NOT NULL,
            status         varchar(20)    NOT NULL,
            created_by     varchar(60)    NOT NULL,
            analyst        varchar(60),
            version        integer        NOT NULL,
            created_at     timestamptz    NOT NULL,
            updated_at     timestamptz    NOT NULL,
            CHECK (amount > 0 AND annual_rate > 0 AND monthly_income > 0 AND months > 0)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX one_open_request_per_applicant ON credit_request (applicant_dni)
        WHERE status NOT IN ('APPROVED', 'REJECTED', 'CANCELLED')
    """)
    op.execute("CREATE INDEX credit_request_queue ON credit_request (status, id)")
    op.execute("""
        CREATE TABLE credit_request_event (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id  bigint      NOT NULL REFERENCES credit_request (id),
            version     integer     NOT NULL,
            action      varchar(20) NOT NULL,
            actor       varchar(60) NOT NULL,
            role        varchar(20) NOT NULL,
            from_status varchar(20),
            to_status   varchar(20) NOT NULL,
            reason      varchar(500),
            details     jsonb       NOT NULL,
            at          timestamptz NOT NULL,
            UNIQUE (request_id, version)
        )
    """)
    op.execute("""
        CREATE FUNCTION refuse_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'credit_request_event is append-only';
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON credit_request_event
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_change()
    """)


def downgrade() -> None:
    op.execute("DROP TABLE credit_request_event")
    op.execute("DROP TABLE credit_request")
    op.execute("DROP FUNCTION refuse_audit_change")
