"""Approval rules, individual review steps and review cycles."""
from alembic import op
import sqlalchemy as sa

revision = '0002_approval_routes'
down_revision = '0001_initial'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('purchase_requests') as batch:
        batch.add_column(sa.Column('review_cycle', sa.Integer(), nullable=False, server_default='0'))
    op.create_table('approval_rules',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('min_cents', sa.Integer(), nullable=False),
        sa.Column('max_cents', sa.Integer(), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(20), nullable=False),
        sa.UniqueConstraint('min_cents', 'max_cents', 'sequence', name='uq_approval_route_step'),
        sa.CheckConstraint('min_cents >= 1 AND max_cents >= min_cents', name='ck_approval_amount_range'),
    )
    op.create_table('approval_steps',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('request_id', sa.String(32), sa.ForeignKey('purchase_requests.id'), nullable=False),
        sa.Column('cycle', sa.Integer(), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(20), nullable=False),
        sa.Column('state', sa.String(16), nullable=False),
        sa.Column('delegated_to', sa.String(32), sa.ForeignKey('users.id')),
        sa.Column('decided_by', sa.String(32), sa.ForeignKey('users.id')),
        sa.Column('decided_at', sa.DateTime(timezone=True)),
        sa.Column('due_at', sa.DateTime(timezone=True)),
        sa.UniqueConstraint('request_id', 'cycle', 'sequence', name='uq_request_step'),
    )
    op.create_index('ix_approval_steps_request_id', 'approval_steps', ['request_id'])


def downgrade():
    op.drop_index('ix_approval_steps_request_id', table_name='approval_steps')
    op.drop_table('approval_steps')
    op.drop_table('approval_rules')
    with op.batch_alter_table('purchase_requests') as batch:
        batch.drop_column('review_cycle')
