"""누구인지 정하지 못한 얼굴에 남아 있던 특징값을 지워요.

얼굴 특징값은 동의한 아이로 정했거나 그 아이들이 후보로 남은 얼굴에만 둬요. 이 판부터 새 사진은 그렇게 저장하고,
여기서는 그전에 쌓인 것(아이도 후보도 없는 얼굴)을 비워요. 선생님이 나중에 아이를 정하면 사진에서 다시 읽어요.
"""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = depends_on = None


def upgrade():
    op.execute("UPDATE class_photo_faces SET embedding=NULL "
               "WHERE embedding IS NOT NULL AND child_id IS NULL AND candidates='[]'::jsonb")


def downgrade():
    # 지운 특징값은 되살리지 않아요. 필요하면 사진에서 다시 읽어요.
    pass
