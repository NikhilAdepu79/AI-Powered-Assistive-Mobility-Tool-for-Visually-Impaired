import cv2
import uvicorn
import time
import os
import shutil
import subprocess
import sys
import numpy as np
import asyncio
from datetime import datetime, timedelta
from typing import Optional, List
import smtplib
import ssl
from dotenv import load_dotenv

# --- FastAPI & Security ---
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Depends, HTTPException, status
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles

# --- Database (SQLAlchemy) ---
from sqlalchemy import create_engine, Column, Integer, String, DateTime
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.ext.declarative import declarative_base

# --- Password Hashing & JWT Tokens ---
from passlib.context import CryptContext
from jose import JWTError, jwt
from pydantic import BaseModel

# --- Computer Vision ---
from ultralytics import YOLO

# --- Load Environment Variables ---
load_dotenv()

# ==============================================================================
# 1. DATABASE SETUP (SQLITE)
# ==============================================================================
DATABASE_URL = "sqlite:///./users.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    account_created = Column(DateTime, default=datetime.utcnow)
    last_sign_in = Column(DateTime, default=datetime.utcnow)
    videos_uploaded = Column(Integer, default=0)

Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ==============================================================================
# 2. SECURITY & AUTHENTICATION
# ==============================================================================
SECRET_KEY = "a_very_secret_key_that_should_be_changed"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

class UserCreate(BaseModel):
    email: str
    password: str
    
class ContactForm(BaseModel):
    name: str
    email: str
    message: str

class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    email: Optional[str] = None

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

async def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
        token_data = TokenData(email=email)
    except JWTError:
        raise credentials_exception
    user = db.query(User).filter(User.email == token_data.email).first()
    if user is None:
        raise credentials_exception
    return user

# ==============================================================================
# 3. FASTAPI APP INITIALIZATION
# ==============================================================================
app = FastAPI()

if not os.path.exists("temp_files"):
    os.makedirs("temp_files")
app.mount("/temp_files", StaticFiles(directory="temp_files"), name="temp_files")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==============================================================================
# 4. AUTHENTICATION & CONTACT ENDPOINTS
# ==============================================================================
@app.post("/signup", status_code=status.HTTP_201_CREATED)
def create_user(user: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == user.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    hashed_password = get_password_hash(user.password)
    new_user = User(email=user.email, hashed_password=hashed_password)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return {"message": "User created successfully"}

@app.post("/token", response_model=Token)
async def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user.last_sign_in = datetime.utcnow()
    db.commit()
    access_token = create_access_token(
        data={"sub": user.email}, expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    return {"access_token": access_token, "token_type": "bearer"}
    
@app.post("/contact")
def handle_contact_form(form_data: ContactForm):
    SENDER_EMAIL = os.getenv("EMAIL_ADDRESS")
    SENDER_PASSWORD = os.getenv("EMAIL_PASSWORD")
    RECEIVER_EMAIL = SENDER_EMAIL

    if not SENDER_EMAIL or not SENDER_PASSWORD:
        raise HTTPException(status_code=500, detail="Email service is not configured on the server.")

    email_message = f"""\
Subject: New Message from {form_data.name} via Mobility Assist App

From: {form_data.name} <{form_data.email}>

Message:
{form_data.message}
"""
    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
            server.login(SENDER_EMAIL, SENDER_PASSWORD)
            server.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, email_message.encode("utf-8"))
        return {"message": "Message sent successfully!"}
    except Exception as e:
        print(f"Failed to send email: {e}")
        raise HTTPException(status_code=500, detail="An error occurred while trying to send the message.")

# ==============================================================================
# 5. PROFILE ENDPOINT
# ==============================================================================
@app.get("/profile")
def get_user_profile(current_user: User = Depends(get_current_user)):
    return {
        "email": current_user.email,
        "account_created": current_user.account_created,
        "last_sign_in": current_user.last_sign_in,
        "videos_uploaded": current_user.videos_uploaded
    }

# ==============================================================================
# 6. CORE COMPUTER VISION LOGIC
# ==============================================================================
coco_model = YOLO("yolov8n.pt")
zebra_model = YOLO("other_zebramodel.pt")
colors = { "person": (0, 255, 0), "car": (0, 0, 255), "truck": (0, 0, 255), "bus": (0, 0, 255), "motorbike": (0, 0, 255), "bicycle": (0, 0, 255), "traffic light": (0, 165, 255), "zebra crossing": (255, 0, 0), }
heights = { "person": 170, "car": 150, "truck": 300, "bus": 300, "motorbike": 120, "bicycle": 110, "traffic light": 50, "zebra crossing": 10, }

def get_direction(x1, x2, frame_width):
    center = (x1 + x2) // 2
    if center < frame_width // 3: return "left"
    elif center > 2 * frame_width // 3: return "right"
    else: return "center"

def estimate_distance(real_height_cm, pixel_height, focal_length=650):
    if pixel_height <= 0: return None
    return (real_height_cm * focal_length) / pixel_height / 100

def process_single_frame(frame) -> (np.ndarray, List[str]):
    output_frame = frame.copy()
    detection_texts = []
    
    results_coco = coco_model.predict(output_frame, verbose=False, device='cpu')
    for result in results_coco:
        for box in result.boxes:
            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
            label = result.names[int(box.cls[0])]
            if label in colors:
                h = y2 - y1
                dist = estimate_distance(heights.get(label, 100), h)
                direction = get_direction(x1, x2, output_frame.shape[1])
                display_label = f"{label} {dist:.1f}m {direction}" if dist else f"{label} {direction}"
                cv2.rectangle(output_frame, (x1, y1), (x2, y2), colors[label], 2)
                cv2.putText(output_frame, display_label, (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.9, colors[label], 2)
                detection_texts.append(display_label)
                
    results_zebra = zebra_model.predict(output_frame, verbose=False, device='cpu')
    for result in results_zebra:
        for box in result.boxes:
            label = result.names[int(box.cls[0])].lower()
            if "zebra" in label:
                x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                h = y2 - y1
                dist = estimate_distance(heights.get("zebra crossing", 10), h)
                direction = get_direction(x1, x2, output_frame.shape[1])
                display_label = f"zebra crossing {dist:.1f}m {direction}" if dist else f"zebra crossing {direction}"
                cv2.rectangle(output_frame, (x1, y1), (x2, y2), colors["zebra crossing"], 2)
                cv2.putText(output_frame, display_label, (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.9, colors["zebra crossing"], 2)
                detection_texts.append(display_label)

    return output_frame, detection_texts

def generate_audio_from_text(text: str, output_path: str):
    tts_script = f'''
import pyttsx3
try:
    engine = pyttsx3.init()
    engine.setProperty("rate", 190)
    engine.save_to_file("""{text}""", r"{output_path}")
    engine.runAndWait()
except Exception as e:
    print(f"TTS Error: {{e}}")
'''
    try:
        subprocess.run([sys.executable, "-c", tts_script], check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        print(f"Error running TTS subprocess: {e.stderr}")

# ==============================================================================
# 7. DASHBOARD API ENDPOINTS
# ==============================================================================
class ConnectionManager:
    def __init__(self): self.active_connections: list[WebSocket] = []
    async def connect(self, websocket: WebSocket): await websocket.accept(); self.active_connections.append(websocket)
    def disconnect(self, websocket: WebSocket): self.active_connections.remove(websocket)
    async def broadcast(self, message: str): 
        for connection in self.active_connections: await connection.send_text(message)

manager = ConnectionManager()

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True: await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

async def live_detection_generator():
    cap = cv2.VideoCapture(0)
    try:
        last_announced = {}
        ANNOUNCE_INTERVAL = 3
        while True:
            ret, frame = cap.read()
            if not ret: break
            processed_frame, detection_texts = process_single_frame(frame)
            now = time.time()
            for text in detection_texts:
                label = text.split(" ")[0]
                if now - last_announced.get(label, 0) > ANNOUNCE_INTERVAL:
                    await manager.broadcast(text)
                    last_announced[label] = now

            (flag, encodedImage) = cv2.imencode(".jpg", processed_frame)
            if not flag: continue
            yield (b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + bytearray(encodedImage) + b'\r\n')
            await asyncio.sleep(0.01)
    finally:
        print("Client disconnected, releasing camera.")
        cap.release()

@app.get("/live_feed")
async def live_feed():
    return StreamingResponse(live_detection_generator(), media_type="multipart/x-mixed-replace; boundary=frame")

async def process_uploaded_image(file: UploadFile, unique_id: str):
    temp_dir = f"temp_files/{unique_id}"
    os.makedirs(temp_dir, exist_ok=True)
    contents = await file.read()
    nparr = np.frombuffer(contents, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(status_code=400, detail="Could not decode image file.")
    
    processed_img, detection_texts = process_single_frame(img)
    
    image_output_path = os.path.join(temp_dir, f"processed_{file.filename}")
    audio_output_path = os.path.join(temp_dir, "feedback.wav")
    cv2.imwrite(image_output_path, processed_img)
    
    audio_url = None
    if detection_texts:
        summary_text = ". ".join(detection_texts)
        generate_audio_from_text(summary_text, audio_output_path)
        if os.path.exists(audio_output_path):
             audio_url = f"/temp_files/{unique_id}/feedback.wav"
    
    return f"/temp_files/{unique_id}/processed_{file.filename}", audio_url

def process_uploaded_video(video_path: str, unique_id: str):
    cap = cv2.VideoCapture(video_path)
    target_width, target_height = 1920, 1080
    target_fps = int(cap.get(cv2.CAP_PROP_FPS)) or 30
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    output_dir = f"temp_files/{unique_id}"
    os.makedirs(output_dir, exist_ok=True)
    
    video_out_path = os.path.join(output_dir, "output_video_only.mp4")
    audio_log_path = os.path.join(output_dir, "audio_log.txt")
    tts_output_path = os.path.join(output_dir, "output_audio.wav")
    final_output_path = os.path.join(output_dir, "final_video_with_audio.mp4")

    out = cv2.VideoWriter(video_out_path, fourcc, target_fps, (target_width, target_height))
    with open(audio_log_path, "w", encoding="utf-8") as f: f.write("")
    
    last_announced = {}
    ANNOUNCE_INTERVAL = 3
    
    while True:
        ret, frame = cap.read()
        if not ret: break
        frame = cv2.resize(frame, (target_width, target_height))
        processed_frame, detection_texts = process_single_frame(frame.copy())
        now = time.time()
        with open(audio_log_path, "a", encoding="utf-8") as f:
            for text in detection_texts:
                label = text.split(" ")[0]
                if now - last_announced.get(label, 0) > ANNOUNCE_INTERVAL:
                    f.write(text + "\n")
                    last_announced[label] = now
        out.write(processed_frame)
    cap.release()
    out.release()
    
    video_only_url = f"/temp_files/{unique_id}/output_video_only.mp4"
    audio_only_url = None
    final_video_url = None

    with open(audio_log_path, "r", encoding="utf-8") as f: lines = f.read().splitlines()
    if lines:
        joined_text = ". ".join(lines).replace('"', ' ').replace("'", ' ')
        generate_audio_from_text(joined_text, tts_output_path)
        if os.path.exists(tts_output_path):
            audio_only_url = f"/temp_files/{unique_id}/output_audio.wav"
            try:
                cmd = ["ffmpeg", "-y", "-i", video_out_path, "-i", tts_output_path, "-c:v", "libx264", "-c:a", "aac", "-shortest", final_output_path]
                subprocess.run(cmd, check=True, capture_output=True, text=True)
                final_video_url = f"/temp_files/{unique_id}/final_video_with_audio.mp4"
            except (subprocess.CalledProcessError, FileNotFoundError) as e:
                print(f"Error during FFMPEG processing: {e}")
                final_video_url = video_only_url
            
    return video_only_url, audio_only_url, final_video_url or video_only_url

@app.post("/process_upload")
async def process_upload(file: UploadFile = File(...), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    unique_id = str(time.time()).replace(".", "")
    if file.content_type.startswith("video/"):
        current_user.videos_uploaded += 1
        db.commit()
        temp_dir = f"temp_files/{unique_id}"
        os.makedirs(temp_dir, exist_ok=True)
        temp_file_path = os.path.join(temp_dir, file.filename)
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        video_only, audio_only, final_video = process_uploaded_video(temp_file_path, unique_id)
        
        return JSONResponse(content={
            "type": "video",
            "video_only_url": video_only,
            "audio_only_url": audio_only,
            "final_video_url": final_video
        })

    elif file.content_type.startswith("image/"):
        image_url, audio_url = await process_uploaded_image(file, unique_id)
        return JSONResponse(content={"type": "image", "image_url": image_url, "audio_url": audio_url})
    else:
        raise HTTPException(status_code=400, detail="Unsupported file type")

# ==============================================================================
# 8. MAIN EXECUTION BLOCK
# ==============================================================================
if __name__ == "__main__":
    if shutil.which("ffmpeg") is None:
        print("WARNING: FFMPEG is not installed or not in the system's PATH.")
    uvicorn.run(app, host="0.0.0.0", port=8000)

