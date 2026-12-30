"use strict";
const guide = document.querySelector("#guide");
const boxes = [...guide.querySelectorAll('input[type="checkbox"]')];
const meter = guide.querySelector("progress");
const counter = document.querySelector("#counter");
const nextLink = document.querySelector("#next");
const statusLine = document.querySelector("#save");
const finish = document.querySelector("#finish form");
const dialog = guide.querySelector("dialog");
let version = Number(guide.dataset.version);
let pending = 0;
let failed = false;
let queue = Promise.resolve();

function update() {
    const next = boxes.findIndex(box => !box.checked);
    const count = boxes.filter(box => box.checked).length;
    counter.textContent = count + " von " + boxes.length + " erledigt";
    meter.value = count;
    nextLink.href = next < 0 ? "#finish" : "#item-" + next;
    nextLink.textContent = next < 0 ? "Zum Abschluss" : "Zum nächsten Punkt";
}

async function save(index, checked) {
    if (failed) return;
    try {
        const response = await fetch(location.pathname + "/progress", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({index, checked, version, ticket: guide.dataset.ticket})
        });
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (result.version !== version + 1) throw new Error();
        version = result.version;
        if (--pending === 0) {
            finish.querySelector("button").disabled = false;
            statusLine.textContent = "Gespeichert";
        }
    } catch {
        failed = true;
        boxes.forEach(box => box.disabled = true);
        statusLine.textContent = "Speichern unbestätigt. Bitte neu laden.";
        document.querySelector("#reload").hidden = false;
    }
}

boxes.forEach((box, index) => {
    box.disabled = false;
    box.addEventListener("change", () => {
        const checked = box.checked;
        update();
        pending++;
        finish.querySelector("button").disabled = true;
        statusLine.textContent = "Wird gespeichert …";
        queue = queue.then(() => save(index, checked));
    });
});
finish.addEventListener("submit", event => {
    const url = new URL(finish.action);
    url.searchParams.set("version", version);
    finish.action = url.href;
    if (failed || pending || (meter.value < boxes.length &&
        !confirm("Es sind noch Punkte offen. Ist der Batteriewechsel trotzdem vollständig erledigt?"))) {
        event.preventDefault();
    }
});
const zoom = document.querySelector("#zoom");
function setZoom(active) {
    dialog.classList.toggle("zoomed", active);
    zoom.textContent = active ? "Verkleinern" : "Vergrößern";
    const detail = dialog.querySelector(".detail");
    detail.scrollLeft = (detail.scrollWidth - detail.clientWidth) / 2;
    detail.scrollTop = (detail.scrollHeight - detail.clientHeight) / 2;
}
zoom.addEventListener("click", () => setZoom(!dialog.classList.contains("zoomed")));
dialog.querySelector("img").addEventListener("click", () => zoom.click());
guide.querySelectorAll(".photo").forEach(link => {
    link.addEventListener("click", event => {
        event.preventDefault();
        const image = link.querySelector("img");
        const large = dialog.querySelector("img");
        large.src = image.src;
        large.alt = image.alt;
        dialog.querySelector("p").textContent = image.alt;
        dialog.showModal();
        setZoom(true);
    });
});
update();
window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
});
window.addEventListener("load", () => {
    if (!version || location.hash || window.scrollY > 0) return;
    const target = boxes[Number(guide.dataset.resume)]?.parentElement || document.querySelector("#finish");
    target.scrollIntoView({block: "start"});
});
