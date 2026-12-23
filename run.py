"""One-command launcher for the MyKawach Exam Marks Upload Window Scheduler."""

import sys

def main() -> None:
    try:
        import uvicorn
    except ImportError:
        print("Missing dependencies. Install them first with:")
        print("    pip install -r requirements.txt")
        sys.exit(1)

    print("Starting  Exam Marks Upload Window Scheduler...")
    print("Open http://127.0.0.1:8000 in your browser (API docs: http://127.0.0.1:8000/docs)")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)


if __name__ == "__main__":
    main()
