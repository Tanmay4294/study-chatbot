from sqlalchemy import select
from fastapi import HTTPException
from .models.user import Workspace

def owned_workspace(db, user, workspace_id=None):
    query = select(Workspace).where(Workspace.owner_id == user.id)
    if workspace_id is not None:
        query = query.where(Workspace.id == workspace_id)
    workspace = db.scalar(query)
    if workspace is None:
        raise HTTPException(404, "Workspace unavailable")
    return workspace
