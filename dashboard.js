/* ================================
   SESSION GUARD (DO NOT REMOVE)
================================ */
const name = localStorage.getItem("shopkeeperName");
const date = localStorage.getItem("sessionDate");
const startTime = localStorage.getItem("sessionStartTime");

if (!name || !date || !startTime) {
    window.location.replace("index.html");
    throw new Error("Session not initialized");
}

document.getElementById("sessionInfo").innerText =
    `Shopkeeper: ${name} | Date: ${date}`;

/* ================================
   SESSION HEADERS
================================ */
const headers = {
    "X-Session-Name": name,
    "X-Session-Date": date,
    "X-Session-Start": startTime
};

/* ================================
   ELEMENT REFERENCES
================================ */
const container = document.getElementById("videoContainer");
const cameraFeed = document.getElementById("cameraFeed");
const roiBox = document.getElementById("roiBox");

const cameraBtn = document.getElementById("cameraBtn");
const countBtn = document.getElementById("startCountBtn");
const resetBtn = document.getElementById("resetBtn");
const finishBtn = document.getElementById("finishBtn");
const countDisplay = document.querySelector('.header .count');

/* ================================
   STATE VARIABLES
================================ */
let cameraOn = false;
let isDrawing = false;
let startX = 0;
let startY = 0;
let streamToken = null;
let counting = false;

// Poll backend for current count every 500ms
async function pollCount() {
    try {
        const res = await fetch('http://127.0.0.1:5000/current_count', { headers });
        if (!res.ok) return;
        const d = await res.json();
        if (countDisplay) countDisplay.innerText = `Count: ${d.total_count}`;
    } catch (e) {
        // ignore
    }
}
setInterval(pollCount, 500);

/* ================================
   CAMERA START / STOP
================================ */
cameraBtn.onclick = async () => {
    if (!cameraOn) {
        const res = await fetch("http://127.0.0.1:5000/start_camera", { headers });
        const data = await res.json();

        streamToken = data.stream_token;
        cameraFeed.src = `http://127.0.0.1:5000/video_feed?token=${streamToken}`;

        cameraBtn.innerText = "Stop Camera";
        cameraOn = true;
    } else {
        await fetch("http://127.0.0.1:5000/stop_camera", { headers });

        cameraFeed.src = "";
        roiBox.style.display = "none";

        cameraBtn.innerText = "Start Camera";
        cameraOn = false;
        counting = false;
        countBtn.innerText = "Start Counting";
    }
};

/* ================================
   ROI DRAWING (STABLE VERSION)
================================ */
container.addEventListener("pointerdown", (e) => {
    if (!cameraOn) return;

    const rect = container.getBoundingClientRect();
    isDrawing = true;

    startX = e.clientX - rect.left;
    startY = e.clientY - rect.top;

    roiBox.style.left = startX + "px";
    roiBox.style.top = startY + "px";
    roiBox.style.width = "0px";
    roiBox.style.height = "0px";
    roiBox.style.display = "block";
});

container.addEventListener("pointermove", (e) => {
    if (!isDrawing) return;

    const rect = container.getBoundingClientRect();
    const currentX = e.clientX - rect.left;
    const currentY = e.clientY - rect.top;

    roiBox.style.left = Math.min(startX, currentX) + "px";
    roiBox.style.top = Math.min(startY, currentY) + "px";
    roiBox.style.width = Math.abs(currentX - startX) + "px";
    roiBox.style.height = Math.abs(currentY - startY) + "px";
});

container.addEventListener("pointerup", async () => {
    if (!isDrawing) return;
    isDrawing = false;

    const r = roiBox.getBoundingClientRect();
    const c = container.getBoundingClientRect();

    await fetch("http://127.0.0.1:5000/set_roi", {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({
            x: r.left - c.left,
            y: r.top - c.top,
            w: r.width,
            h: r.height,
            displayWidth: c.width,
            displayHeight: c.height
        })
    });
});

/* ================================
   START / STOP COUNTING (ONE BUTTON)
================================ */
countBtn.onclick = async () => {
    const res = await fetch("http://127.0.0.1:5000/toggle_counting", { headers });
    const data = await res.json();

    counting = data.counting;
    countBtn.innerText = counting ? "Stop Counting" : "Start Counting";
};


resetBtn.onclick = async () => {
    try {
        const res = await fetch('http://127.0.0.1:5000/reset_counter', { headers });
        const d = await res.json();
        if (countDisplay) countDisplay.innerText = `Count: ${d.total_count}`;
        alert('Counter reset');
    } catch (e) {
        alert('Reset failed');
    }
};
/* ================================
   FINISH & SAVE (VIDEO + REPORT)
================================ */
finishBtn.onclick = async () => {
    try {
        const res = await fetch("http://127.0.0.1:5000/finish_and_save", { headers });
        if (!res.ok) { alert('Finish failed'); return; }
        const data = await res.json();

        alert(
            `Session Saved Successfully!\n\n` +
            `Location: ${data.folder}\n` +
            `Video: ${data.video}\n` +
            `Report: ${data.report}\n` +
            `Total Count: ${data.total_count}`
        );
    } catch (e) {
        alert('Error finishing session');
    }
};

/* ================================
   NEW SESSION (GO BACK TO START)
================================ */
const newSessionBtn = document.getElementById("newSessionBtn");
newSessionBtn.onclick = () => {
    if (confirm('Are you sure you want to start a new session? Current session data will be lost if not saved.')) {
        // Clear session data
        localStorage.removeItem("shopkeeperName");
        localStorage.removeItem("sessionDate");
        localStorage.removeItem("sessionStartTime");
        
        // Redirect to start page
        window.location.href = "index.html";
    }
};