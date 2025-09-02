import os
import shutil
from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import List
import time
import json
from datetime import datetime
from pathlib import Path

# Import CORSMiddleware
from fastapi.middleware.cors import CORSMiddleware
import asyncio # New: Import asyncio for simulating async operations

from SCPI_LLM.pdfprocessor import PDFProcessor # Assuming this module exists

app = FastAPI()
# app.mount("/static", StaticFiles(directory="static"), name="static")

# Define allowed origins
origins = [
    "http://localhost",
    "http://localhost:8000",
    "http://localhost:8080",
    "http://127.0.0.1",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:8080",
    "http://localhost:63342",  # Add your frontend running address
    "null"  # Allow requests with no origin (e.g., Postman)
]

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],  # Allow all methods, including GET, POST, DELETE, OPTIONS etc.
    allow_headers=["*"],  # Allow all request headers
)

# File storage directories - using absolute path
UPLOAD_DIR = "D:/uploads"
PROCESSED_DIR = os.path.join(UPLOAD_DIR, "processed")
DOWNLOAD_METADATA_FILE = os.path.join(PROCESSED_DIR, "downloads.json")

# Ensure directories exist
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(PROCESSED_DIR, exist_ok=True)

# Global dictionary to store processing task status
# key: original uploaded file name (e.g., "example.pdf")
# value: a dictionary containing status (received/processing/success/failed), message, progress, etc.
processing_tasks_status = {}


# Helper function: Load download metadata
def load_download_metadata():
    if os.path.exists(DOWNLOAD_METADATA_FILE):
        with open(DOWNLOAD_METADATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


# Helper function: Save download metadata
def save_download_metadata(metadata):
    with open(DOWNLOAD_METADATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, ensure_ascii=False, indent=4)


# Background task for PDF processing
async def process_pdf_to_json_background(original_filename: str, input_pdf_path: str, output_dir: str):
    """
    Background logic for processing PDF files to JSON.
    This function updates the global processing_tasks_status dictionary.
    """
    print(f"Background task: Starting PDF processing for: {input_pdf_path}")

    # Ensure task status is initialized, re-initialize if lost for some reason
    if original_filename not in processing_tasks_status:
        processing_tasks_status[original_filename] = {
            "status": "processing",
            "message": "文件正在处理中...",
            "progress": 0, # Initialize progress
            "start_time": datetime.now().isoformat(),
            "output_json_filename": None,
            "saved_path": None
        }
    else:
        # Update status to processing (if it was received before)
        processing_tasks_status[original_filename].update({
            "status": "processing",
            "message": "文件正在处理中...",
            "progress": 0, # Reset progress
            "start_time": datetime.now().isoformat()
        })

    try:
        # Simulate progress updates for the frontend
        for i in range(1, 101):
            # Check if the task has been cancelled externally
            if processing_tasks_status.get(original_filename, {}).get("status") == "cancelled":
                print(f"Background task for {original_filename} detected cancellation. Aborting processing.")
                return # Abort processing if cancelled

            if i % 10 == 0: # Update progress every 10% for demonstration
                processing_tasks_status[original_filename]["progress"] = i
                processing_tasks_status[original_filename]["message"] = f"处理中... ({i}%)"
            await asyncio.sleep(0.1) # Simulate work, adjust as needed

        # Actual PDF processing
        processor = PDFProcessor(input_pdf_path, output_dir)
        markdown_filepath, output_json_filepath = processor.process_pdf(
            vision_model='qwen2.5vl:7b',
            text_extraction_model='qwen2.5:7b',
        )

        if not output_json_filepath or not os.path.exists(output_json_filepath):
            print(f"Background task: PDF file processing failed, no valid JSON file generated: {output_json_filepath}")
            processing_tasks_status[original_filename].update({
                "status": "failed",
                "message": f"文件 '{original_filename}' 处理失败，未生成SCPI JSON数据或JSON文件不存在。",
                "end_time": datetime.now().isoformat(),
                "progress": 100 # Mark as 100% for completion (even if failed)
            })
            return  # Background task failed, return directly

        output_json_filename = os.path.basename(output_json_filepath)

        print(f"Background task: PDF file processing completed, JSON output to: {output_json_filepath}")

        # Update status to success
        processing_tasks_status[original_filename].update({
            "status": "success",
            "message": f"文件 '{original_filename}' 已成功处理并生成JSON。",
            "output_json_filename": output_json_filename,
            "saved_path": output_json_filepath,
            "end_time": datetime.now().isoformat(),
            "progress": 100 # Mark as 100% for completion
        })

        # Update download metadata only upon successful processing
        metadata = load_download_metadata()
        new_download_entry = {
            "name": output_json_filename,
            "url": output_json_filename,
            "size": os.path.getsize(output_json_filepath) if output_json_filepath and os.path.exists(
                output_json_filepath) else 0,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        metadata.insert(0, new_download_entry)
        save_download_metadata(metadata)

    except Exception as e:
        print(f"Background task: PDF processing core logic failed: {e}")
        # Update status to failed
        processing_tasks_status[original_filename].update({
            "status": "failed",
            "message": f"文件 '{original_filename}' 处理过程中发生错误: {str(e)}",
            "end_time": datetime.now().isoformat(),
            "progress": 0 # Reset progress on failure or set to last known
        })


@app.get("/")
async def read_root():
    """
    Root path, used to test if the server is online.
    """
    return {"message": "文件处理服务器已运行！"}


@app.post("/upload/")
async def upload_file(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """
    Upload and process PDF files.
    File processing will now happen in the background, immediately returning an upload success response.
    """
    if not file.filename.endswith(".pdf"):
        raise HTTPException(status_code=400, detail="只允许上传PDF文件。")

    original_filename = file.filename
    file_location = os.path.join(UPLOAD_DIR, original_filename)  # Save using original filename

    try:
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        with open(file_location, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        print(f"文件 '{original_filename}' 成功保存到 UPLOAD_DIR。")

        # Initialize task status as "received"
        processing_tasks_status[original_filename] = {
            "status": "received",
            "message": "文件已上传成功，等待处理...",
            "progress": 0,
            "upload_time": datetime.now().isoformat(),
            "original_path": file_location
        }

        # Do NOT add the processing task here directly. It will be triggered by /start_processing/{task_id}
        print(f"文件 '{original_filename}' 已上传并等待手动处理。")

        # Immediately return 202 Accepted response
        return JSONResponse(status_code=202, content={
            "status": "accepted",
            "message": f"文件 '{original_filename}' 已成功上传，等待手动触发处理。",
            "task_id": original_filename  # Client can use this ID to query status
        })
    except Exception as e:
        print(f"文件上传失败: {e}")
        raise HTTPException(status_code=500, detail=f"文件上传失败: {str(e)}")


# New status query API
@app.get("/status/{task_id}")
async def get_task_status(task_id: str):
    """
    Query the processing status of a specific task (file).
    task_id is usually the original uploaded file name.
    """
    status_info = processing_tasks_status.get(task_id)
    if status_info:
        return JSONResponse(status_code=200, content=status_info)
    else:
        raise HTTPException(status_code=404, detail=f"未找到任务 '{task_id}' 的状态。")

@app.post("/start_processing/{task_id}")
async def start_processing(background_tasks: BackgroundTasks, task_id: str):
    """
    Manually trigger file processing task.
    task_id: The original uploaded file name (same as the task_id returned by the upload API).
    """
    # Check if the task exists and its status is "received"
    task_status = processing_tasks_status.get(task_id)
    if not task_status:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task_status["status"] != "received":
        raise HTTPException(status_code=400, detail="任务状态不允许启动处理。")

    # Start the background task
    background_tasks.add_task(
        process_pdf_to_json_background,
        task_id,
        task_status["original_path"],
        PROCESSED_DIR
    )
    # Update task status to "processing" immediately
    task_status.update({
        "status": "processing",
        "message": "文件处理已启动...",
        "start_time": datetime.now().isoformat(),
        "progress": 0 # Reset progress when starting processing
    })
    return JSONResponse(status_code=200, content={"status": "success", "message": "任务已启动"})


@app.get("/download/")
async def list_downloads():
    """
    List all downloadable files.
    """
    metadata = load_download_metadata()
    # Filter out non-existent files
    existing_files = []
    for item in metadata:
        file_path = os.path.join(PROCESSED_DIR, item["url"])
        if os.path.exists(file_path):
            existing_files.append(item)
    save_download_metadata(existing_files)  # Update metadata, remove non-existent entries
    return JSONResponse(status_code=200, content={"status": "success", "files": existing_files})


@app.get("/download/{file_name}")
async def download_file(file_name: str):
    """
    Download the specified file.
    """
    file_path = os.path.join(PROCESSED_DIR, file_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="文件未找到。")

    return FileResponse(path=file_path, filename=file_name, media_type="application/octet-stream")


@app.delete("/clear_processed_files/")
async def clear_processed_files():
    """
    Clear all processed files, original uploaded files, and their metadata.
    """
    try:
        # Clear all files in PROCESSED_DIR, including downloads.json
        for f_name in os.listdir(PROCESSED_DIR):
            f_path = os.path.join(PROCESSED_DIR, f_name)
            if os.path.isfile(f_path):
                os.remove(f_path)

        # Clear all original uploaded files in UPLOAD_DIR
        for f_name in os.listdir(UPLOAD_DIR):
            f_path = os.path.join(UPLOAD_DIR, f_name)
            if os.path.isfile(f_path):
                os.remove(f_path)

        # Clear metadata file (if it was deleted above, an empty file will be recreated here)
        save_download_metadata([])

        # Clear in-memory task status
        processing_tasks_status.clear()

        return JSONResponse(status_code=200,
                            content={"status": "success", "message": "所有已处理文件、原始上传文件和元数据已清除。"})
    except Exception as e:
        print(f"Server failed to clear files: {str(e)}")
        raise HTTPException(status_code=500, detail=f"清除文件失败: {str(e)}")


@app.delete("/delete_uploaded_file/{file_name}")
async def delete_uploaded_file(file_name: str):
    """
    Delete a specific uploaded file (original PDF) and its associated task status.
    This is used when a user cancels an upload or wants to remove a failed/received file.
    """
    file_path = os.path.join(UPLOAD_DIR, file_name)
    print(f"Attempting to delete file: {file_path}")

    try:
        if os.path.exists(file_path):
            os.remove(file_path)
            print(f"File '{file_name}' successfully deleted from UPLOAD_DIR.")
        else:
            print(f"File '{file_name}' not found in UPLOAD_DIR, no physical file to delete.")

        # Remove from in-memory task status
        if file_name in processing_tasks_status:
            # If the task was processing, and we cancel it, we should mark it as cancelled
            # This is important for the background task to stop gracefully
            if processing_tasks_status[file_name].get("status") == "processing":
                processing_tasks_status[file_name]["status"] = "cancelled"
                processing_tasks_status[file_name]["message"] = "处理已取消，文件已删除。"
            else:
                del processing_tasks_status[file_name]
            print(f"Task status for '{file_name}' cleared from memory.")
        else:
            print(f"No task status found for '{file_name}'.")


        # Also remove from download metadata if it somehow ended up there (e.g., if it was a processed file that we want to cancel before download)
        # However, for this specific endpoint, we primarily target original uploaded PDFs.
        # If the user wants to delete a *processed JSON* file, they should use clearAllDownloads, or a separate specific delete for processed files.
        # For now, this endpoint only handles the original PDF and its task status.

        return JSONResponse(status_code=200, content={
            "status": "success",
            "message": f"文件 '{file_name}' 及其状态已成功删除。"
        })
    except Exception as e:
        print(f"Error deleting file '{file_name}': {str(e)}")
        raise HTTPException(status_code=500, detail=f"删除文件失败: {str(e)}")

