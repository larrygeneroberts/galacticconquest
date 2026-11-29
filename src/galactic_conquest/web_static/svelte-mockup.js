"use strict";

const $ = (selector) => document.querySelector(selector);
const sourceSelect = $("#origin-select");
const destinationSelect = $("#destination-select");
const shipSlider = $("#ship-count");
const planets = new Map(
  Array.from(document.querySelectorAll(".map-planet")).map((planet) => [
    planet.dataset.label,
    {
      label: planet.dataset.label,
      owner: planet.dataset.owner,
      x: Number(planet.dataset.x),
      y: Number(planet.dataset.y),
      name: planet.querySelector(".planet-label").textContent.split("·")[1].trim(),
      ships: planet.dataset.label === "A" ? 42 : 16,
    },
  ]),
);

let toastTimer;

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 2800);
}

function updateShipSlider() {
  const min = Number(shipSlider.min);
  const max = Number(shipSlider.max);
  const value = Number(shipSlider.value);
  $("#ship-count-value").textContent = String(value);
  shipSlider.style.setProperty(
    "--ship-progress",
    `${((value - min) / (max - min)) * 100}%`,
  );
}

function updateMapSelection() {
  const origin = sourceSelect.value;
  const destination = destinationSelect.value;

  for (const marker of document.querySelectorAll(".map-planet")) {
    const isOrigin = marker.dataset.label === origin;
    const isDestination = marker.dataset.label === destination;
    marker.classList.toggle("selected-origin", isOrigin);
    marker.classList.toggle("selected-destination", isDestination);
    marker.setAttribute("aria-pressed", String(isOrigin || isDestination));
  }

  const source = planets.get(origin);
  const target = planets.get(destination);
  const route = $("#active-route");
  route.setAttribute("x1", String(source.x));
  route.setAttribute("y1", String(source.y));
  route.setAttribute("x2", String(target.x));
  route.setAttribute("y2", String(target.y));
  const pulse = document.querySelector(".route-pulse");
  pulse.setAttribute("cx", String((source.x + target.x) / 2));
  pulse.setAttribute("cy", String((source.y + target.y) / 2));

  $("#destination-intel").textContent = target.owner === "enemy"
    ? `${target.name} is a rival system. Expect resistance.`
    : `${target.name} is unclaimed. A fleet can establish your presence.`;
}

function selectPlanet(marker) {
  if (marker.dataset.owner === "player") {
    sourceSelect.value = marker.dataset.label;
    const maxShips = planets.get(marker.dataset.label).ships;
    shipSlider.max = String(maxShips);
    shipSlider.value = String(Math.min(Number(shipSlider.value), maxShips));
    updateShipSlider();
    $(".available-ships").textContent = `${maxShips} available`;
    $(".ship-count-cap").textContent = `MAX ${maxShips}`;
    showToast(`${marker.dataset.label} selected as fleet origin.`);
  } else {
    destinationSelect.value = marker.dataset.label;
    showToast(`${marker.dataset.label} selected as destination.`);
  }
  updateMapSelection();
}

document.querySelectorAll(".map-planet").forEach((marker) => {
  marker.addEventListener("click", () => selectPlanet(marker));
  marker.addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === " ") && !event.repeat) {
      event.preventDefault();
      marker.click();
    }
  });
});

sourceSelect.addEventListener("change", () => {
  const maxShips = planets.get(sourceSelect.value).ships;
  shipSlider.max = String(maxShips);
  shipSlider.value = String(Math.min(Number(shipSlider.value), maxShips));
  updateShipSlider();
  $(".available-ships").textContent = `${maxShips} available`;
  $(".ship-count-cap").textContent = `MAX ${maxShips}`;
  updateMapSelection();
});

destinationSelect.addEventListener("change", updateMapSelection);

shipSlider.addEventListener("input", () => {
  updateShipSlider();
});

$("#order-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const origin = planets.get(sourceSelect.value);
  const destination = planets.get(destinationSelect.value);
  showToast(`${shipSlider.value} ships en route: ${origin.name} → ${destination.name}.`);
});

$("#end-turn").addEventListener("click", () => {
  const round = Number($("#round-number").textContent) + 1;
  $("#round-number").textContent = String(round).padStart(2, "0");
  showToast(`Round ${round} started. This is a visual mockup.`);
});

$("#copy-code").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText("GC-7A31");
    showToast("Demo room code copied.");
  } catch {
    showToast("Demo room code: GC-7A31.");
  }
});

$("#center-map").addEventListener("click", () => {
  $(".map-viewport").scrollTo({ left: 0, behavior: "smooth" });
});

document.querySelectorAll(".nav-item").forEach((item) => {
  item.addEventListener("click", () => {
    if (!item.classList.contains("active")) {
      showToast("Navigation is illustrative in this mockup.");
    }
  });
});

updateMapSelection();
updateShipSlider();
