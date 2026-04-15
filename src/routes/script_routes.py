"""Script upload endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, UploadFile

from utils.http.routes import validate_file_extension, success_response


router = APIRouter(tags=["Scripts"])


@router.post("/scripts/upload")
async def upload_script(
    file: UploadFile = File(...),
    agent_id: Optional[str] = Form(default=None),
):
    """Upload a Python script for agent execution.
    
    Uploads a .py file to the scripts sandbox directory. Scripts can define
    custom tools, transformations, or agent behaviors. Path traversal attacks
    are prevented via resolved path validation.
    
    Args:
        file (UploadFile): Python script file to upload (must have .py extension)
        agent_id (str, optional): Optional agent ID to associate with this script
    
    Returns:
        dict: Upload confirmation containing:
            - status: "uploaded"
            - agent_id: Associated agent ID (if provided)
            - script_name: Filename of uploaded script
            - script_path: Absolute path where script was saved
            - size: File size in bytes
    
    Raises:
        HTTPException: 400 if file is not a .py file
        HTTPException: 400 if path escapes sandbox directory (path traversal attempt)
    """
    from fastapi import HTTPException
    
    filename = Path(file.filename or "").name
    validate_file_extension(filename, [".py"])

    sandbox_root = Path("./scripts").resolve()
    sandbox_root.mkdir(parents=True, exist_ok=True)

    target = (sandbox_root / filename).resolve()
    if not str(target).startswith(str(sandbox_root)):
        raise HTTPException(status_code=400, detail="Invalid upload path")

    content = await file.read()
    target.write_bytes(content)

    return success_response(
        "uploaded",
        agent_id=agent_id,
        script_name=target.name,
        script_path=str(target),
        size=len(content),
    )
