from flask import Flask, Response, request, jsonify, send_file
from flask_cors import CORS
import cv2
import numpy as np
import time
import uuid
import os
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

app = Flask(__name__)
CORS(app)

camera = None
camera_running = False
camera_index = None
# Default camera index used when the user does not supply one.
# Change this value to switch the default camera (e.g. 0 for built-in, 1 for USB).
DEFAULT_CAMERA_INDEX = 1

roi = None
frame_width = None
frame_height = None

# Session
active_sessions = {}
shopkeeper_name = None
session_date = None
session_start_time = None

# Counting
counting_active = False
total_count = 0
object_present = False

# Recording
recording_enabled = False   # set by button
video_writer = None
record_start_time = None
record_end_time = None
session_folder = None
video_path = None
frame_count = 0  # track frames written

bg_subtractor = cv2.createBackgroundSubtractorMOG2(
    history=100, varThreshold=30, detectShadows=False
)

# ---------------- HELPERS ----------------

def valid_session_headers(req):
    global shopkeeper_name, session_date, session_start_time
    shopkeeper_name = req.headers.get("X-Session-Name")
    session_date = req.headers.get("X-Session-Date")
    session_start_time = req.headers.get("X-Session-Start")
    return shopkeeper_name and session_date and session_start_time


def try_open(index, backend=None, wait=0.5):
    try:
        if backend is not None:
            cap = cv2.VideoCapture(index, backend)
        else:
            cap = cv2.VideoCapture(index)
        time.sleep(wait)
        if cap is not None and cap.isOpened():
            return cap
        try:
            cap.release()
        except:
            pass
    except Exception:
        pass
    return None


def open_camera(preferred_index=None):
    global camera, frame_width, frame_height, camera_index

    # release any existing camera
    try:
        if camera is not None:
            camera.release()
            camera = None
    except Exception:
        pass

    backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, None]

    # If user specified a preferred index, try that first with all backends
    if preferred_index is not None:
        for b in backends:
            cap = try_open(preferred_index, backend=b)
            if cap:
                camera = cap
                camera_index = preferred_index
                break

    # If not opened yet, probe indices 0..4 using preferred backends
    if camera is None:
        for idx in range(0, 5):
            for b in backends:
                cap = try_open(idx, backend=b)
                if cap:
                    camera = cap
                    camera_index = idx
                    break
            if camera is not None:
                break

    if camera is None or not camera.isOpened():
        camera = None
        return False

    # Grab a frame to warm up and read dimensions
    ret, frame = camera.read()
    if not ret or frame is None:
        # still accept camera, but set defaults
        frame_width = int(camera.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
        frame_height = int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)
        return True

    frame_width = int(frame.shape[1])
    frame_height = int(frame.shape[0])
    return True


def init_recording():
    global video_writer, record_start_time, session_folder, video_path

    if video_writer is not None and video_writer.isOpened():
        return

    base = "D:/records" # Change this to your desired base directory
    os.makedirs(base, exist_ok=True)

    session_folder = os.path.join(base, f"{shopkeeper_name}_{session_date}")
    os.makedirs(session_folder, exist_ok=True)

    video_path = os.path.join(session_folder, "recording.avi")

    # MJPEG codec is universally supported on Windows
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    video_writer = cv2.VideoWriter(
        video_path, fourcc, 20.0, (frame_width, frame_height)
    )
    
    if not video_writer.isOpened():
        print(f"ERROR: VideoWriter failed to open for {video_path}", flush=True)
        video_writer = None
        return
    
    print(f"VideoWriter opened: {video_path} ({frame_width}x{frame_height})", flush=True)
    record_start_time = datetime.now()


def stop_recording():
    global video_writer, record_end_time, frame_count
    if video_writer:
        try:
            video_writer.release()
            print(f"VideoWriter released successfully. Frames written: {frame_count}", flush=True)
        except Exception as e:
            print(f"Error releasing VideoWriter: {e}", flush=True)
        finally:
            video_writer = None
            frame_count = 0
    record_end_time = datetime.now()


def process_counting(frame):
    global total_count, object_present

    try:
        if frame is None or frame.size == 0:
            return frame

        if not counting_active or roi is None:
            return frame

        x, y, w, h = roi

        # Validate ROI dimensions
        if w <= 0 or h <= 0:
            return frame

        try:
            h_frame, w_frame = frame.shape[:2]
        except:
            return frame

        # Clamp ROI to frame bounds
        x = max(0, min(x, w_frame - 1))
        y = max(0, min(y, h_frame - 1))
        w = max(0, min(w, w_frame - x))
        h = max(0, min(h, h_frame - y))

        # minimum ROI size to avoid issues
        if w < 10 or h < 10:
            return frame

        roi_frame = frame[y:y+h, x:x+w]
        if roi_frame is None or roi_frame.size == 0:
            return frame

        fg = bg_subtractor.apply(roi_frame)
        if fg is None or fg.size == 0:
            return frame

        _, th = cv2.threshold(fg, 200, 255, cv2.THRESH_BINARY)
        if th is None or th.size == 0:
            return frame

        contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        # Simple presence-based detection: increment once when an object appears
        # inside the ROI (transitions from no-object to object present).
        detected = any(cv2.contourArea(c) > 500 for c in contours)

        if detected and not object_present:
            total_count += 1
            object_present = True

        if not detected:
            object_present = False
    except Exception as e:
        print(f"process_counting error: {e}", flush=True)

    return frame


def overlay(frame):
    try:
        h, w = frame.shape[:2]
        text = f"COUNT: {total_count}"
        scale = 1
        thickness = 2
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
        x = max(10, w - tw - 20)
        y = 30
        cv2.putText(frame, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 255, 0), thickness)
    except Exception as e:
        print("overlay error:", e)
    return frame


def generate_pdf_report(pdf_path, shopkeeper_name, session_date, record_start_time, record_end_time, total_count):
    """Generate a PDF report with session details."""
    try:
        c = canvas.Canvas(pdf_path, pagesize=letter)
        width, height = letter
        
        # Title
        c.setFont("Helvetica-Bold", 16)
        c.drawString(50, height - 50, "Conveyor Counter Session Report")
        
        # Session Details
        c.setFont("Helvetica", 12)
        y_pos = height - 100
        line_height = 20
        
        c.drawString(50, y_pos, f"Shopkeeper Name: {shopkeeper_name}")
        y_pos -= line_height
        c.drawString(50, y_pos, f"Date: {session_date}")
        y_pos -= line_height
        c.drawString(50, y_pos, f"Start Time: {record_start_time}")
        y_pos -= line_height
        c.drawString(50, y_pos, f"End Time: {record_end_time}")
        y_pos -= line_height * 1.5
        
        # Total Count (highlighted)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(50, y_pos, f"Total Count: {total_count}")
        y_pos -= line_height * 1.5
        
        # Footer
        c.setFont("Helvetica", 10)
        c.drawString(50, 30, f"Report generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        
        c.save()
        print(f"PDF report saved: {pdf_path}", flush=True)
    except Exception as e:
        print(f"Error generating PDF report: {e}", flush=True)


# ---------------- STREAM LOOP ----------------

def generate_frames():
    global camera_running, video_writer, recording_enabled, frame_count

    while camera_running:
        ret, frame = camera.read()
        if not ret or frame is None:
            time.sleep(0.05)
            continue

        try:
            # Ensure frame is valid
            if frame.size == 0:
                time.sleep(0.01)
                continue

            if roi:
                try:
                    x, y, w, h = roi
                    if w > 0 and h > 0:
                        cv2.rectangle(frame, (x, y), (x+w, y+h), (0, 255, 0), 2)
                except Exception as e:
                    print(f"ROI draw error: {e}", flush=True)

            frame = process_counting(frame)
            frame = overlay(frame)

            # Recording (guarded)
            if recording_enabled:
                try:
                    init_recording()
                    if video_writer and video_writer.isOpened():
                        # Validate frame format before writing
                        if frame.dtype != np.uint8:
                            frame = frame.astype(np.uint8)
                        
                        h, w = frame.shape[:2]
                        if w != frame_width or h != frame_height:
                            frame = cv2.resize(frame, (frame_width, frame_height))
                        
                        ret = video_writer.write(frame)
                        if not ret:
                            print(f"Frame write failed. Frame shape: {frame.shape}, dtype: {frame.dtype}", flush=True)
                        else:
                            frame_count += 1
                except Exception as e:
                    print(f"recording write error: {e}", flush=True)

            ok, buffer = cv2.imencode(".jpg", frame)
            if not ok:
                time.sleep(0.01)
                continue

            yield (b"--frame\r\n"
                   b"Content-Type: image/jpeg\r\n\r\n" + buffer.tobytes() + b"\r\n")
        except Exception as e:
            print(f"generate_frames error: {e}", flush=True)
            time.sleep(0.05)
            continue


# ---------------- ROUTES ----------------

@app.route("/start_camera")
def start_camera():
    if not valid_session_headers(request):
        return "Invalid session", 403

    token = str(uuid.uuid4())
    active_sessions[token] = True

    global camera_running
    if not camera_running:
        # allow optional camera index via query param `cam` or header `X-Camera-Index`
        cam_idx = None
        try:
            cam_q = request.args.get('cam')
            if cam_q is None:
                cam_q = request.headers.get('X-Camera-Index')
            if cam_q is not None and str(cam_q).strip() != '':
                cam_idx = int(cam_q)
        except Exception:
            cam_idx = None

        # If the client didn't provide a camera index, use the DEFAULT_CAMERA_INDEX.
        if cam_idx is None:
            cam_idx = DEFAULT_CAMERA_INDEX

        if not open_camera(preferred_index=cam_idx):
            print(f"open_camera failed for index={cam_idx}", flush=True)
            return "Camera failed", 500
        camera_running = True

    return jsonify({"stream_token": token})


@app.route("/toggle_counting")
def toggle_counting():
    global counting_active, recording_enabled
    try:
        # Validate session but don't enforce strictly for toggle
        valid_session_headers(request)
        
        counting_active = not counting_active
        recording_enabled = True   # once enabled, stays enabled
        print(f"Counting toggled: {counting_active}", flush=True)
        return jsonify({"counting": counting_active})
    except Exception as e:
        print(f"toggle_counting error: {e}", flush=True)
        return jsonify({"error": str(e)}), 500


@app.route("/stop_camera")
def stop_camera():
    global camera_running, camera, active_sessions

    camera_running = False
    stop_recording()

    if camera:
        camera.release()
        camera = None

    active_sessions.clear()

    return jsonify({"stopped": True})


@app.route("/reset_counter")
def reset_counter():
    global total_count, object_present
    total_count = 0
    object_present = False
    return jsonify({"total_count": total_count})


@app.route("/current_count")
def current_count():
    return jsonify({"total_count": total_count})


@app.route("/finish_and_save")
def finish_and_save():
    global camera_running, camera, recording_enabled, counting_active, roi

    camera_running = False
    recording_enabled = False
    counting_active = False
    roi = None
    
    stop_recording()

    if camera:
        camera.release()
        camera = None

    report_path = os.path.join(session_folder, "report.pdf")
    generate_pdf_report(report_path, shopkeeper_name, session_date, record_start_time, record_end_time, total_count)

    return jsonify({
        "folder": session_folder,
        "video": "recording.avi",
        "report": "report.pdf",
        "total_count": total_count
    })


@app.route("/set_roi", methods=["POST"])
def set_roi():
    global roi
    d = request.json
    sx = frame_width / d["displayWidth"]
    sy = frame_height / d["displayHeight"]
    roi = (
        int(d["x"] * sx),
        int(d["y"] * sy),
        int(d["w"] * sx),
        int(d["h"] * sy)
    )
    return jsonify({"status": "roi_set"})


@app.route("/video_feed")
def video_feed():
    token = request.args.get("token")
    if token not in active_sessions:
        return "Unauthorized", 403

    return Response(
        generate_frames(),
        mimetype="multipart/x-mixed-replace; boundary=frame"
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
