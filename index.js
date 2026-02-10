document.getElementById("startSessionBtn").onclick = () => {
    const name = shopkeeperName.value.trim();
    const date = sessionDate.value;

    if (!name || !date) {
        alert("Enter name and date");
        return;
    }

    localStorage.setItem("shopkeeperName", name);
    localStorage.setItem("sessionDate", date);
    localStorage.setItem("sessionStartTime", new Date().toISOString());

    window.location.href = "dashboard.html";
};