"""Initial requests, users and audit events.

Revision ID: 0001_initial
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('users',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('email', sa.String(254), nullable=False, unique=True),
        sa.Column('role', sa.String(20), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
    )
    op.create_table('purchase_requests',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('requester_id', sa.String(32), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('title', sa.String(140), nullable=False),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('justification', sa.Text(), nullable=False),
        sa.Column('status', sa.String(24), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('reviewed_by', sa.String(32), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_purchase_requests_requester_id', 'purchase_requests', ['requester_id'])
    op.create_table('audit_events',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('request_id', sa.String(32), sa.ForeignKey('purchase_requests.id'), nullable=False),
        sa.Column('actor_id', sa.String(32), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('action', sa.String(30), nullable=False),
        sa.Column('previous_status', sa.String(24), nullable=True),
        sa.Column('current_status', sa.String(24), nullable=False),
        sa.Column('details', sa.JSON(), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_audit_events_request_id', 'audit_events', ['request_id'])


def downgrade():
    op.drop_index('ix_audit_events_request_id', table_name='audit_events')
    op.drop_table('audit_events')
    op.drop_index('ix_purchase_requests_requester_id', table_name='purchase_requests')
    op.drop_table('purchase_requests')
    op.drop_table('users')
