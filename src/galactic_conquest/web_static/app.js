"use strict";

const $ = (selector) => document.querySelector(selector);
const STORAGE_KEY = "galactic-conquest-game-code";
const ACCESS_KEY = "galactic-conquest-access-code";
const READY_KEY = "galactic-conquest-awaiting-ready";
const MAP_Y_SCALE = 2;
const COLORS = {
  green: "#55d6a5",
  red: "#fb7185",
  blue: "#60a5fa",
  cyan: "#38bdf8",
  yellow: "#fbbf24",
  magenta: "#c084fc",
  white: "#f8fafc",
};
const PLANET_EVENT_HIGHLIGHT_TYPES = new Set([
  "production_increased",
  "production_decreased",
  "ownership_changed",
]);
const NON_ACKNOWLEDGEABLE_EVENT_TYPES = new Set([
  "production_increased",
  "production_decreased",
]);

let gameCode = "";
let state = null;
let pendingReadyState = null;
let refreshTimer = null;

function showNotice(message = "") {
  $("#notice").textContent = message;
}

function renderPlayerAssignments() {
  const playerCount = Number($("#new-game-form input[name=players]").value);
  const count = Number.isInteger(playerCount)
    ? Math.max(2, Math.min(7, playerCount))
    : 2;
  const assignments = $("#player-assignments");
  const previous = [...assignments.querySelectorAll("select")].map(
    (select) => select.value,
  );
  const options = [
    ["human", "Human"],
    ["low", "Computer - Low"],
    ["medium", "Computer - Medium"],
    ["high", "Computer - High"],
  ];
  assignments.replaceChildren();
  for (let index = 0; index < count; index += 1) {
    const label = document.createElement("label");
    const name = document.createElement("span");
    const select = document.createElement("select");
    const playerNumber = index + 1;
    const selected = options.some(([value]) => value === previous[index])
      ? previous[index]
      : "human";

    label.className = "seat-assignment-row";
    name.textContent = `Player ${playerNumber}`;
    select.id = `player-assignment-${index}`;
    select.setAttribute("aria-label", `Player ${playerNumber} assignment`);
    select.dataset.playerId = String(index);
    for (const [value, text] of options) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      select.append(option);
    }
    select.value = selected;
    label.append(name, select);
    assignments.append(label);
  }
}

function getAccessCode() {
  return sessionStorage.getItem(ACCESS_KEY) || "";
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("Accept", "application/json");
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (getAccessCode()) headers.set("X-Access-Code", getAccessCode());
  if (gameCode) {
    headers.set("X-Game-Code", gameCode);
    const seat = sessionStorage.getItem(`gc-seat-${gameCode}`);
    if (seat !== null) headers.set("X-Player-ID", seat);
    const hostToken = sessionStorage.getItem(`gc-host-${gameCode}`);
    if (hostToken) headers.set("X-Host-Token", hostToken);
    const seatToken = sessionStorage.getItem(`gc-seat-token-${gameCode}`);
    if (seatToken) headers.set("X-Seat-Token", seatToken);
  }

  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  if (response.status === 204) return null;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status}).`);
  return body;
}

function setVisible(element, visible) {
  element.hidden = !visible;
}

function colorFor(name) {
  return COLORS[name] || "#9aa9bd";
}

function planetEventHighlightType(events) {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const type = events[index]?.type;
    if (PLANET_EVENT_HIGHLIGHT_TYPES.has(type)) return type;
  }
  return null;
}

function mapCoordinateY(planet) {
  return planet.y * MAP_Y_SCALE + 1.5;
}

function fleetProgress(fleet, planets) {
  if (Number.isFinite(fleet.progress)) {
    return Math.max(0, Math.min(1, fleet.progress));
  }
  const origin = planets.find((planet) => planet.label === fleet.origin);
  const destination = planets.find((planet) => planet.label === fleet.destination);
  if (!origin || !destination) return 0;
  const travelTime = Math.max(
    1,
    Math.ceil(Math.hypot(destination.x - origin.x, destination.y - origin.y) * 0.5),
  );
  const turnsLeft = Number.isFinite(fleet.turnsLeft) ? fleet.turnsLeft : travelTime;
  return Math.max(0, Math.min(1, (travelTime - turnsLeft) / travelTime));
}

function createSvgElement(tag, attributes = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

function shadeColor(hex, amount) {
  const value = Number.parseInt(hex.slice(1), 16);
  const channels = [16, 8, 0].map((shift) => (value >> shift) & 0xff);
  const adjusted = channels.map((channel) => Math.round(
    channel + ((amount > 0 ? 255 : 0) - channel) * Math.abs(amount),
  ));
  return `#${adjusted.map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
}

function renderMap(planets, fleets) {
  const map = $("#galaxy-map");
  map.replaceChildren();
  const byLabel = new Map(planets.map((planet) => [planet.label, planet]));
  const definitions = createSvgElement("defs");
  const gradientIds = new Map();
  planets.forEach((planet, index) => {
    const color = planet.ownerColor
      ? colorFor(planet.ownerColor)
      : "#536b83";
    const id = `planet-gradient-${index}`;
    gradientIds.set(planet.label, id);
    const gradient = createSvgElement("radialGradient", {
      id,
      cx: "29%",
      cy: "25%",
      r: "78%",
    });
    gradient.append(
      createSvgElement("stop", {
        offset: "0%",
        "stop-color": shadeColor(color, 0.72),
      }),
      createSvgElement("stop", {
        offset: "48%",
        "stop-color": color,
      }),
      createSvgElement("stop", {
        offset: "100%",
        "stop-color": shadeColor(color, -0.72),
      }),
    );
    definitions.append(gradient);
  });
  map.append(definitions);

  for (const fleet of fleets) {
    const origin = byLabel.get(fleet.origin);
    const destination = byLabel.get(fleet.destination);
    if (!origin || !destination) continue;
    map.append(createSvgElement("line", {
      x1: String(origin.x + 1.5),
      y1: String(mapCoordinateY(origin)),
      x2: String(destination.x + 1.5),
      y2: String(mapCoordinateY(destination)),
      stroke: colorFor(fleet.ownerColor),
      "stroke-dasharray": "0.8 0.45",
      "stroke-opacity": "0.7",
      "stroke-width": "0.13",
    }));
  }
  map.append(createSvgElement("line", {
    class: "order-preview-route",
  }));
  for (const planet of planets) {
    const hasPendingEvents = Array.isArray(planet.events) && planet.events.length > 0;
    const isSource = planet.known && planet.ownerId === state.activePlayerId;
    const group = createSvgElement("g", {
      class: hasPendingEvents ? "planet-marker planet-event" : "planet-marker",
      transform: `translate(${planet.x + 1.5} ${mapCoordinateY(planet)})`,
      role: "button",
      tabindex: "0",
      "aria-label": `Planet ${planet.label}, fleet ${isSource ? "source" : "destination"}`,
      "data-planet-label": planet.label,
    });
    const fill = planet.ownerColor
      ? colorFor(planet.ownerColor)
      : "#536b83";
    if (hasPendingEvents) {
      group.append(createSvgElement("circle", {
        class: "planet-event-ring",
        cx: "0",
        cy: "0",
        r: "1.25",
      }));
    }
    group.append(
      createSvgElement("circle", {
        class: "planet-hit-area",
        cx: "0",
        cy: "0",
        r: "1.45",
      }),
      createSvgElement("circle", {
        class: "planet-selection-ring",
        cx: "0",
        cy: "0",
        r: "1.35",
      }),
      createSvgElement("circle", {
        class: "planet-glow",
        cx: "0",
        cy: "0",
        r: "1.14",
        fill,
      }),
      createSvgElement("circle", {
        class: "planet-sphere",
        cx: "0",
        cy: "0",
        r: "0.78",
        fill: `url(#${gradientIds.get(planet.label)})`,
      }),
      createSvgElement("circle", {
        class: "planet-highlight",
        cx: "-0.2",
        cy: "-0.24",
        r: "0.14",
      }),
    );
    const label = createSvgElement("text", { x: "0", y: "2.1" });
    label.textContent = planet.label;
    group.append(label);
    map.append(group);
  }
  for (const fleet of fleets) {
    if (!fleet.showShip) continue;
    const origin = byLabel.get(fleet.origin);
    const destination = byLabel.get(fleet.destination);
    if (!origin || !destination) continue;
    const progress = fleetProgress(fleet, planets);
    const x = origin.x + 1.5 + (destination.x - origin.x) * progress;
    const originY = mapCoordinateY(origin);
    const destinationY = mapCoordinateY(destination);
    const y = originY + (destinationY - originY) * progress;
    const angle = Math.atan2(
      destinationY - originY,
      destination.x - origin.x,
    ) * 180 / Math.PI + 90;
    const ship = createSvgElement("g", {
      class: "fleet-ship",
      transform: `translate(${x} ${y}) rotate(${angle}) scale(1.3)`,
    });
    ship.append(createSvgElement("circle", {
      class: "fleet-ship-glow",
      cx: "0",
      cy: "0",
      r: "0.9",
      fill: colorFor(fleet.ownerColor),
    }));
    ship.append(createSvgElement("path", {
      class: "fleet-ship-hull",
      d: "M0 -1.05 L0.23 -0.18 L0.62 0.48 L0.56 0.72 L0.12 0.5 L0 0.86 L-0.12 0.5 L-0.56 0.72 L-0.62 0.48 L-0.23 -0.18 Z",
      fill: colorFor(fleet.ownerColor),
      stroke: "#f8fafc",
      "stroke-width": "0.09",
    }));
    ship.append(createSvgElement("path", {
      class: "fleet-ship-cockpit",
      d: "M0 -0.68 L0.13 -0.1 L0 0.16 L-0.13 -0.1 Z",
    }));
    ship.append(createSvgElement("path", {
      class: "fleet-ship-engine",
      d: "M-0.15 0.62 L0 1.04 L0.15 0.62 Z",
    }));
    map.append(ship);
  }
}

function syncMapPlanetSelection() {
  const origin = $("#order-form select[name=origin]");
  const destination = $("#order-form select[name=destination]");
  const originPlanet = state?.planets.find((planet) => planet.label === origin.value);
  const destinationPlanet = state?.planets.find(
    (planet) => planet.label === destination.value,
  );
  const route = $("#galaxy-map .order-preview-route");
  if (originPlanet && destinationPlanet && route) {
    route.setAttribute("x1", String(originPlanet.x + 1.5));
    route.setAttribute("y1", String(mapCoordinateY(originPlanet)));
    route.setAttribute("x2", String(destinationPlanet.x + 1.5));
    route.setAttribute("y2", String(mapCoordinateY(destinationPlanet)));
    route.style.display = origin.disabled || destination.disabled ? "none" : "inline";
    const map = $("#galaxy-map");
    const mapScroll = map.parentElement;
    if (
      mapScroll.scrollWidth > mapScroll.clientWidth
      && !origin.disabled
      && !destination.disabled
    ) {
      const routeCenter = (originPlanet.x + destinationPlanet.x + 3) / 2;
      const scrollTarget = (routeCenter * map.clientWidth) / 80
        - mapScroll.clientWidth / 2;
      mapScroll.scrollLeft = Math.max(
        0,
        Math.min(scrollTarget, mapScroll.scrollWidth - mapScroll.clientWidth),
      );
    }
  }
  for (const marker of $("#galaxy-map").querySelectorAll(".planet-marker")) {
    const label = marker.dataset.planetLabel;
    const isOrigin = origin.value === label;
    const isDestination = destination.value === label;
    marker.classList.toggle("selected-origin", isOrigin);
    marker.classList.toggle("selected-destination", isDestination);
    marker.setAttribute("aria-pressed", String(isOrigin || isDestination));
    marker.setAttribute(
      "aria-disabled",
      String(origin.disabled || destination.disabled),
    );
  }
}

function fillPlanetList(planets) {
  const list = $("#planet-list");
  list.replaceChildren();
  const discoveredPlanets = planets.filter((planet) => planet.known);
  if (!discoveredPlanets.length) {
    list.append(emptyItem("No planets have been discovered."));
    return;
  }
  for (const planet of discoveredPlanets) {
    const row = document.createElement("li");
    row.className = "planet-item";
    const pendingEvents = Array.isArray(planet.events) ? planet.events : [];
    const highlightType = planetEventHighlightType(pendingEvents);
    const title = document.createElement("div");
    title.className = "planet-title";
    if (planet.ownerColor) {
      const dot = document.createElement("span");
      dot.className = "owner-dot";
      dot.style.backgroundColor = colorFor(planet.ownerColor);
      title.append(dot);
    }
    title.append(document.createTextNode(planet.label));
    row.append(title);
    const details = document.createElement("div");
    details.className = "planet-detail";
    const initialProduction = Number.isInteger(planet.initialProduction)
      ? planet.initialProduction
      : planet.production;
    details.textContent = `Ships ${planet.ships} · Production ${planet.production}/${initialProduction} · Kill ${planet.killPercent}%`;
    row.append(details);
    if (pendingEvents.length) {
      row.classList.add("planet-item-event");
      if (highlightType) row.classList.add(`planet-item-event-${highlightType}`);
      for (const planetEvent of pendingEvents) {
        const eventRow = document.createElement("div");
        eventRow.className = "planet-event-row";
        const eventNote = document.createElement("span");
        eventNote.className = "planet-event-note";
        if (PLANET_EVENT_HIGHLIGHT_TYPES.has(planetEvent.type)) {
          eventNote.classList.add(`planet-event-note-${planetEvent.type}`);
        }
        eventNote.textContent = planetEvent.message;
        eventRow.append(eventNote);
        if (!NON_ACKNOWLEDGEABLE_EVENT_TYPES.has(planetEvent.type)) {
          const acknowledge = document.createElement("button");
          acknowledge.type = "button";
          acknowledge.className = "acknowledge-event";
          acknowledge.dataset.eventId = String(planetEvent.id);
          acknowledge.setAttribute(
            "aria-label",
            `Acknowledge event on planet ${planet.label}`,
          );
          acknowledge.textContent = "Acknowledge";
          eventRow.append(acknowledge);
        }
        row.append(eventRow);
      }
    }
    list.append(row);
  }
}

function fillFleetList(fleets) {
  const list = $("#fleet-list");
  list.replaceChildren();
  if (!fleets.length) {
    list.append(emptyItem("No fleets are currently in transit."));
    return;
  }
  for (const fleet of fleets) {
    const row = document.createElement("li");
    row.className = "data-item";
    row.textContent = `${fleet.ownerName}: ${fleet.ships} ships · ${fleet.origin} → ${fleet.destination} · ${fleet.turnsLeft} round(s)`;
    list.append(row);
  }
}

function fillTicker(messages) {
  const ticker = $("#message-ticker");
  const track = $("#ticker-track");
  const tickerText = Array.isArray(messages)
    ? messages.filter((message) => typeof message === "string").join("  •  ")
    : "";
  if (!tickerText) {
    track.replaceChildren();
    delete track.dataset.content;
    setVisible(ticker, false);
    return;
  }
  setVisible(ticker, true);
  if (track.dataset.content === tickerText) return;
  track.dataset.content = tickerText;
  track.replaceChildren();
  const firstCopy = document.createElement("span");
  firstCopy.textContent = tickerText;
  const secondCopy = firstCopy.cloneNode(true);
  secondCopy.setAttribute("aria-hidden", "true");
  track.append(firstCopy, secondCopy);
}

function emptyItem(message) {
  const row = document.createElement("li");
  row.className = "empty-state";
  row.textContent = message;
  return row;
}

function fillOrders(planets, activePlayerId) {
  const originSelect = $("#order-form select[name=origin]");
  const destinationSelect = $("#order-form select[name=destination]");
  const previousOrigin = originSelect.value;
  const samePlayer = state?.activePlayerId === Number(destinationSelect.dataset.playerId);
  const previousDestination = samePlayer ? destinationSelect.value : "";
  destinationSelect.dataset.playerId = String(activePlayerId);
  const ships = $("#order-form input[name=ships]");
  const previousShips = Number(ships.value);
  originSelect.replaceChildren();
  const placeholder = new Option("Select destination", "");
  placeholder.disabled = true;
  placeholder.selected = true;
  destinationSelect.replaceChildren(placeholder);
  const sources = planets.filter(
    (planet) => planet.known && planet.ownerId === activePlayerId,
  );
  const targets = planets.filter((planet) => !sources.some(
    (source) => source.label === planet.label,
  ));
  for (const planet of sources) {
    const option = document.createElement("option");
    option.value = planet.label;
    option.textContent = `${planet.label} (${planet.ships} ships)`;
    option.dataset.ships = String(planet.ships);
    originSelect.append(option);
  }
  for (const planet of targets) {
    const option = document.createElement("option");
    option.value = planet.label;
    option.textContent = planet.label;
    destinationSelect.append(option);
  }
  const selectedSource = sources.find((planet) => planet.label === previousOrigin)
    || sources[0];
  if (selectedSource) originSelect.value = selectedSource.label;
  if (targets.some((planet) => planet.label === previousDestination)) {
    destinationSelect.value = previousDestination;
  }
  const availableShips = selectedSource?.ships || 1;
  ships.max = String(availableShips);
  ships.value = String(
    Number.isInteger(previousShips) && previousShips > 0
      ? Math.min(previousShips, availableShips)
      : Math.min(10, availableShips),
  );
  const canPlay = state.status === "playing" && sources.length > 0
    && (state.playMode !== "multiple_devices" || state.viewerPlayerId === state.activePlayerId);
  $("#send-order").disabled = !canPlay || !destinationSelect.value;
  originSelect.disabled = !canPlay;
  destinationSelect.disabled = !canPlay || targets.length === 0;
  ships.disabled = !canPlay;
  $("#end-turn").disabled = state.status === "finished"
    || (state.playMode === "multiple_devices" && state.viewerPlayerId !== state.activePlayerId);
}

function renderFinalScores(scores) {
  const list = $("#score-list");
  list.replaceChildren();
  for (const [index, score] of scores.entries()) {
    const row = document.createElement("li");
    row.className = "data-item score-row";
    const label = document.createElement("span");
    if (score.color) {
      const dot = document.createElement("span");
      dot.className = "owner-dot";
      dot.style.backgroundColor = colorFor(score.color);
      label.append(dot);
    }
    label.append(document.createTextNode(
      `${index + 1}. ${score.name} · ${score.planets} planets · ${score.shipsOnPlanets} ships · ${score.production} production`,
    ));
    const value = document.createElement("strong");
    value.textContent = String(score.value);
    row.append(label, value);
    list.append(row);
  }
}

function fillEmpire(empire) {
  const empireName = empire?.name || "All fleets in transit";
  $("#empire-name").textContent = empireName;
  $("#sidebar-player").textContent = empireName;
  $("#empire-color").style.backgroundColor = empire ? colorFor(empire.color) : "transparent";
  $("#metric-planets").textContent = empire ? String(empire.planets) : "—";
  $("#metric-ships").textContent = empire ? String(empire.ships) : "—";
  $("#metric-transit").textContent = empire ? String(empire.transit) : "—";
  $("#metric-production").textContent = empire ? String(empire.production) : "—";
  $("#metric-kill").textContent = empire ? `${empire.killPercent}%` : "—";
}

function fleetsVisibleToCurrentPlayer(gameState) {
  if (gameState.status !== "playing") return gameState.fleets;
  const activePlayer = gameState.players.find(
    (player) => player.id === (gameState.playMode === "multiple_devices" ? gameState.viewerPlayerId : gameState.activePlayerId),
  );
  if (!activePlayer) return [];
  return gameState.fleets.filter((fleet) => (
    Number.isInteger(fleet.ownerId)
      ? gameState.players.find(player => player.id === fleet.ownerId)?.team === activePlayer.team
        && (activePlayer.team !== undefined || fleet.ownerId === activePlayer.id)
      : fleet.ownerName === activePlayer.name
  )).map((fleet) => ({
    ...fleet,
    progress: fleetProgress(fleet, gameState.planets),
    showShip: true,
  }));
}

function showReadyHandoff(nextState) {
  pendingReadyState = nextState;
  sessionStorage.setItem(READY_KEY, gameCode);
  const player = nextState.players.find(
    (candidate) => candidate.id === nextState.activePlayerId,
  );
  $("#ready-player").textContent = player?.name || "Next player";
  $("#app-shell").classList.add("game-active", "handoff-mode");
  setVisible($("#game-sidebar"), false);
  setVisible($("#game-header-meta"), false);
  setVisible($("#home-panel"), false);
  setVisible($("#game-panel"), true);
  setVisible($("#game-settings"), false);
  setVisible($("#game-content"), false);
  setVisible($("#handoff-panel"), true);
}

function acceptPolledState(nextState) {
  if (pendingReadyState) {
    if (nextState.status === "playing") {
      showReadyHandoff(nextState);
    } else {
      render(nextState);
    }
    return;
  }
  if (
    nextState.playMode === "shared_screen"
    && state?.status === "playing"
    && nextState.status === "playing"
    && state.activePlayerId !== nextState.activePlayerId
  ) {
    showReadyHandoff(nextState);
    return;
  }
  render(nextState);
}

function render(nextState) {
  pendingReadyState = null;
  if (sessionStorage.getItem(READY_KEY) === gameCode) {
    sessionStorage.removeItem(READY_KEY);
  }
  state = nextState;
  const separate = state.playMode === "multiple_devices";
  setVisible($("#seat-picker"), separate && state.status !== "lobby");
  const seatSelect = $("#player-seat");
  seatSelect.replaceChildren(new Option("Choose a seat", ""));
  for (const player of state.players.filter((player) => !player.computerSkill
      && (!separate || player.id === state.viewerPlayerId))) {
    seatSelect.add(new Option(player.name, String(player.id)));
  }
  seatSelect.value = separate && state.viewerPlayerId !== null ? String(state.viewerPlayerId) : "";
  seatSelect.disabled = separate;
  if (separate && state.status !== "lobby" && state.viewerPlayerId === null) {
    seatSelect.options[0].textContent = "No seat reserved in this tab";
  }
  $("#app-shell").classList.add("game-active");
  $("#app-shell").classList.remove("handoff-mode");
  setVisible($("#game-sidebar"), true);
  setVisible($("#game-header-meta"), true);
  setVisible($("#home-panel"), false);
  setVisible($("#game-panel"), true);
  setVisible($("#game-settings"), true);
  setVisible($("#game-content"), true);
  setVisible($("#handoff-panel"), false);
  $("#room-code").textContent = gameCode;
  $("#game-name").textContent = state.name || "Galactic Conquest";
  const visibleFleets = fleetsVisibleToCurrentPlayer(state);
  renderMap(state.planets, visibleFleets);
  fillEmpire(state.empire);
  fillPlanetList(state.planets);
  fillFleetList(visibleFleets);
  fillTicker(state.tickerMessages);
  fillOrders(state.planets, state.activePlayerId);
  syncMapPlanetSelection();
  renderEngagement();

  setVisible($("#lobby-panel"), state.status === "lobby");
  if (state.status === "lobby") {
    $("#turn-phase-label").textContent = "LOBBY";
    $("#round-label").textContent = "—";
    $("#turn-title").textContent = "Waiting for players";
    $("#end-turn").disabled = true;
    setVisible($("#final-panel"), false);
    const list = $("#lobby-players");
    list.replaceChildren();
    const seats = $("#lobby-seat");
    const previousSeat = seats.value || String(state.viewerPlayerId ?? "");
    seats.replaceChildren(new Option("Choose a seat", ""));
    for (const player of state.players) {
      const row = document.createElement("li");
      row.textContent = `${player.name} · ${player.computerSkill ? "Computer · Ready" : player.ready ? "Ready" : "Waiting"}`;
      list.append(row);
      if (!player.computerSkill && (!player.ready || player.id === state.viewerPlayerId)) {
        seats.add(new Option(`Seat ${player.id + 1}: ${player.name}`, String(player.id)));
      }
    }
    if ([...seats.options].some(option => option.value === previousSeat)) seats.value = previousSeat;
    const me = state.players.find(player => player.id === state.viewerPlayerId && player.ready);
    setVisible($("#player-name-form"), !me);
    setVisible($("#seat-confirmation"), Boolean(me));
    $("#lobby-heading").textContent = me ? "Your seat is reserved" : "Choose your player name";
    $("#seat-confirmation").textContent = me
      ? `Saved: ${me.name} — Seat ${me.id + 1}. You are ready to play.`
      : "";
    showNotice(me
      ? "Your seat is saved. The game starts automatically when everyone is ready."
      : "Choose your seat and name. The game starts automatically when everyone is ready.");
    return;
  }
  const activePlayer = state.players.find((player) => player.id === state.activePlayerId);
  if (state.status === "finished") {
    $("#turn-phase-label").textContent = "STATUS";
    $("#round-label").textContent = "DONE";
    $("#turn-title").textContent = "Final standings";
    $("#end-turn").textContent = "Game over";
    $("#end-turn").disabled = true;
    setVisible($("#final-panel"), true);
    renderFinalScores(state.finalScores || []);
    showNotice("Every fleet has arrived. The campaign is complete.");
  } else if (state.status === "transit") {
    $("#turn-phase-label").textContent = "TRANSIT";
    $("#round-label").textContent = String(state.turn - state.maxTurns).padStart(2, "0");
    $("#turn-title").textContent = `Round ${state.turn - state.maxTurns}`;
    $("#end-turn").textContent = "Advance transit";
    $("#end-turn").disabled = separate && state.viewerPlayerId === null;
    setVisible($("#final-panel"), false);
    showNotice("Player turns are over. Owned planets continue producing ships as fleets travel.");
  } else {
    $("#turn-phase-label").textContent = "ROUND";
    $("#round-label").textContent = String(state.turn).padStart(2, "0");
    $("#turn-title").textContent = activePlayer
      ? `${activePlayer.name}'s turn`
      : "Round complete";
    $("#end-turn").textContent = "End turn";
    setVisible($("#final-panel"), false);
    if (separate && state.viewerPlayerId !== state.activePlayerId) {
      showNotice(activePlayer ? `Waiting for ${activePlayer.name} to finish their turn.` : "Waiting for the next turn.");
      return;
    }
    showNotice(activePlayer
      ? `Place orders for ${activePlayer.name}, then end the turn.${
        state.players.some((player) => player.computerSkill)
          ? ` Computer opponents act automatically: ${state.players
            .filter((player) => player.computerSkill)
            .map((player) => player.name)
            .join(", ")}.`
          : ""
      }`
      : "");
  }
}

async function loadGame(code) {
  const joined = await api("/api/games/join", {
    method: "POST",
    body: JSON.stringify({ identifier: code.trim() }),
  });
  const previousCode = gameCode;
  gameCode = joined.code;
  let result;
  try { result = await api("/api/game"); }
  catch (error) { gameCode = previousCode; throw error; }
  if (previousCode !== gameCode) {
    $("#lobby-seat").value = "";
    $("#player-name").value = "";
  }
  localStorage.setItem(STORAGE_KEY, gameCode);
  if (result.playMode === "shared_screen" && sessionStorage.getItem(READY_KEY) === gameCode && result.status === "playing") {
    showReadyHandoff(result);
  } else {
    sessionStorage.removeItem(READY_KEY);
    render(result);
  }
  clearInterval(refreshTimer);
  refreshTimer = setInterval(async () => {
    if (!gameCode || (document.hidden && localStorage.getItem("gc-turn-notifications") !== "on")) return;
    try {
      acceptPolledState(await api("/api/game"));
    } catch (error) {
      showNotice(error.message);
    }
  }, 4000);
}

async function showError(error) {
  showNotice(error.message);
  if (error.message.includes("access code")) {
    setVisible($("#access-panel"), true);
  }
}

function renderEngagement() {
  const me = state.players.find(player => player.id === state.viewerPlayerId);
  setVisible($("#rename-panel"), Boolean(me));
  const renameKey = `${gameCode}:${state.viewerPlayerId}`;
  if ($("#rename-name").dataset.player !== renameKey) {
    $("#rename-name").value = me?.name || "";
    $("#rename-name").dataset.player = renameKey;
  }
  const active = state.status === "playing" && state.activePlayerId === state.viewerPlayerId;
  setVisible($("#delete-game"), Boolean(state.isHost));
  $("#copy-rejoin").disabled = !(me && sessionStorage.getItem(`gc-seat-token-${gameCode}`))
    && !(state.playMode === "shared_screen" && state.isHost);
  $("#enable-notifications").textContent = localStorage.getItem("gc-turn-notifications") === "on"
    ? "Disable turn notifications" : "Enable turn notifications";
  $("#enable-notifications").disabled = !("Notification" in window) || Notification.permission === "denied";
  const deadline = state.turnDeadline ? new Date(state.turnDeadline * 1000) : null;
  $("#turn-deadline").textContent = deadline
    ? `Turn due ${deadline.toLocaleString()}. Missed-turn policy: ${state.settings.absentPolicy}.`
    : state.settings?.turnSeconds
      ? `Turn timer: ${state.settings.turnSeconds / 60} minutes. Missed-turn policy: ${state.settings.absentPolicy}. ${state.status === "lobby" ? "Begins when the game starts." : "Inactive after player turns."}`
      : "Turn timer is off.";
  document.title = `${active ? "Your turn — " : ""}${state.name || "Galactic Conquest"}`;
  const notificationKey = `gc-notified-${gameCode}`;
  const turnKey = `${state.turn}:${state.activePlayerId}`;
  if (active && "Notification" in window && Notification.permission === "granted"
      && localStorage.getItem("gc-turn-notifications") === "on" && localStorage.getItem(notificationKey) !== turnKey) {
    localStorage.setItem(notificationKey, turnKey);
    try { new Notification("Your turn", {body: `${me.name}, your turn in ${state.name}.`}); } catch { /* Some mobile browsers require a service worker. */ }
  }
  $("#achievement-list").textContent = (state.achievements || []).length
    ? `Achievements: ${state.achievements.join(" · ")}` : "Achievements: capture a planet to earn First conquest.";
  const reports = $("#round-reports"); reports.replaceChildren();
  for (const report of [...(state.reports || [])].reverse()) {
    const row = document.createElement("li");
    row.textContent = `Round ${report.round}: captured ${report.captured.join(", ") || "none"}; lost ${report.lost.join(", ") || "none"}; ${report.shipsLost} ships lost; ${(report.arrivals || []).length} fleets arrived; production ${report.production} (${report.productionChange >= 0 ? "+" : ""}${report.productionChange}).`;
    for (const battle of report.battles) {
      const detail = document.createElement("p");
      detail.textContent = `${battle.planet}: ${battle.won ? "Victory" : "Defeat"}. Attackers ${battle.attackers} → ${battle.attackerSurvivors}; defenders ${battle.defenders} → ${battle.defenderSurvivors}.`;
      row.append(detail);
    }
    reports.append(row);
  }
  const upgrade = $("#upgrade-planet"); const prior = upgrade.value; upgrade.replaceChildren();
  for (const planet of state.planets.filter(p => p.known && p.ownerId === state.viewerPlayerId)) {
    upgrade.add(new Option(`${planet.label} (${planet.ships} ships)`, planet.label));
  }
  if ([...upgrade.options].some(o => o.value === prior)) upgrade.value = prior;
  $("#buy-upgrade").disabled = !active || !upgrade.options.length;
  const recipients = $("#chat-recipient"); const recipient = recipients.value;
  recipients.replaceChildren(new Option("Everyone", "everyone"), new Option("My team", "team"));
  const alliances = $("#alliance-player"); const alliance = alliances.value; alliances.replaceChildren();
  for (const player of state.players.filter(p => p.id !== state.viewerPlayerId)) {
    recipients.add(new Option(player.name, String(player.id)));
    if (!player.computerSkill && player.team !== me?.team) {
      const offered = (state.allianceOffers || []).some(pair => pair[0] === player.id);
      alliances.add(new Option(`${player.name}${offered ? " (offered alliance)" : ""}`, String(player.id)));
    }
  }
  if ([...recipients.options].some(o => o.value === recipient)) recipients.value = recipient;
  if ([...alliances.options].some(o => o.value === alliance)) alliances.value = alliance;
  $("#send-chat").disabled = !me;
  $("#offer-alliance").disabled = !me || state.status !== "playing" || !alliances.options.length;
  $("#team-status").textContent = me ? `Your team: ${state.players.filter(p => p.team === me.team).map(p => p.name).join(", ")}` : "Reserve a seat to send messages.";
  const chat = $("#chat-messages"); chat.replaceChildren();
  for (const message of state.chat || []) {
    const row = document.createElement("li");
    const audience = message.audience === "everyone" ? "everyone" : message.audience === "team" ? "team" : state.players.find(p => String(p.id) === message.audience)?.name;
    row.textContent = `${message.name} → ${audience}: ${message.message}`; chat.append(row);
  }
  setVisible($("#rematch"), Boolean(state.rematchAvailable));
  setVisible($("#replay-panel"), state.status === "finished" && Boolean(state.replay?.length));
  $("#replay-round").max = String(Math.max(0, (state.replay?.length || 1) - 1));
  $("#team-results").textContent = state.settings?.teams
    ? `Winning team: ${state.players.filter(p => p.team === state.winningTeam).map(p => p.name).join(" + ")}. Team scores: ${(state.teamScores || []).map(t => `${state.players.filter(p => p.team === t.team).map(p => p.name).join(" + ")}: ${t.value}`).join("; ")}` : "";
  $("#personal-record").textContent = "";
  if (state.status === "finished" && me) {
    const mine = state.finalScores.find(score => score.name === me.name);
    if (mine) {
      const key = `gc-record-${me.name.toLocaleLowerCase()}`;
      const best = Math.max(Number(localStorage.getItem(key) || 0), mine.value);
      localStorage.setItem(key, String(best));
      $("#personal-record").textContent = `Your best score in this browser: ${best}.`;
    }
  }
  setVisible($("#challenge-panel"), Boolean(state.settings?.challenge));
  if (state.status === "finished" && $("#replay-round").dataset.active === gameCode) drawReplay();
  if (state.settings?.challenge) {
    $("#challenge-week").textContent = `${state.settings.challenge}: fixed weekly galaxy. Unlimited attempts.`;
    const boardKey = `${gameCode}:${state.status}`;
    if ($("#challenge-leaderboard").dataset.loaded !== boardKey) {
      $("#challenge-leaderboard").dataset.loaded = boardKey;
      api(`/api/challenges?week=${encodeURIComponent(state.settings.challenge)}`).then(data => {
        const board = $("#challenge-leaderboard"); board.replaceChildren();
        for (const row of data.leaderboard) { const entry = document.createElement("li"); entry.textContent = `${row.name}: ${row.score}`; board.append(entry); }
      }).catch(error => showNotice(error.message));
    }
  }
}

$("#new-game-form input[name=players]").addEventListener(
  "input",
  renderPlayerAssignments,
);
renderPlayerAssignments();

$("#new-game-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const computerPlayers = [
    ...$("#player-assignments").querySelectorAll("select"),
  ].map((select) => select.value === "human" ? null : select.value);
  if (computerPlayers.every((skill) => skill !== null)) {
    showNotice("At least one player must be human.");
    return;
  }
  const data = {
    name: String(form.get("name") || "").trim(),
    layout: form.get("layout"), victory: form.get("victory"),
    teams: String(form.get("teams") || "").trim() ? String(form.get("teams")).split(",").map(value => Number(value.trim()) - 1) : null,
    turnSeconds: Number(form.get("turnSeconds")), absentPolicy: form.get("absentPolicy"),
    weeklyChallenge: form.has("weeklyChallenge"),
    players: Number(form.get("players")),
    planets: Number(form.get("planets")),
    turns: Number(form.get("turns")),
    events: form.has("events"),
    eventLevel: form.get("eventLevel"),
    computerPlayers,
    playMode: form.get("playMode"),
  };
  try {
    const result = await api("/api/games", {
      method: "POST",
      body: JSON.stringify(data),
    });
    gameCode = result.code;
    sessionStorage.setItem(`gc-host-${gameCode}`, result.hostToken);
    sessionStorage.removeItem(`gc-seat-${gameCode}`);
    sessionStorage.removeItem(`gc-seat-token-${gameCode}`);
    $("#lobby-seat").value = "";
    $("#player-name").value = "";
    sessionStorage.removeItem(READY_KEY);
    localStorage.setItem(STORAGE_KEY, gameCode);
    render(result.state);
    clearInterval(refreshTimer);
    refreshTimer = setInterval(async () => {
      if (!gameCode || (document.hidden && localStorage.getItem("gc-turn-notifications") !== "on")) return;
      try {
        acceptPolledState(await api("/api/game"));
      } catch (error) {
        showNotice(error.message);
      }
    }, 4000);
  } catch (error) {
    showError(error);
  }
});

async function joinEnteredGame(event) {
  event.preventDefault();
  const code = new FormData(event.currentTarget).get("code");
  try {
    await loadGame(String(code));
  } catch (error) {
    showError(error);
  }
}

$("#join-form").addEventListener("submit", joinEnteredGame);
$("#switch-game-form").addEventListener("submit", joinEnteredGame);

$("#access-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  sessionStorage.setItem(ACCESS_KEY, $("#access-code").value);
  try {
    await api("/api/access-check", { method: "POST" });
    setVisible($("#access-panel"), false);
    showNotice("Server access confirmed.");
    const savedCode = localStorage.getItem(STORAGE_KEY);
    if (savedCode) await loadGame(savedCode);
  } catch (error) {
    sessionStorage.removeItem(ACCESS_KEY);
    showError(error);
  }
});

$("#order-form").addEventListener("change", (event) => {
  if (event.target.name === "origin") {
    const option = event.target.selectedOptions[0];
    const ships = $("#order-form input[name=ships]");
    ships.max = option?.dataset.ships || "1";
    ships.value = String(Math.min(10, Number(ships.max)));
  }
  $("#send-order").disabled = $("#order-form select[name=destination]").disabled
    || !$("#order-form select[name=destination]").value;
  syncMapPlanetSelection();
});

$("#galaxy-map").addEventListener("click", (event) => {
  const marker = event.target.closest(".planet-marker");
  if (!marker || marker.getAttribute("aria-disabled") === "true") return;
  const planet = state?.planets.find(
    (candidate) => candidate.label === marker.dataset.planetLabel,
  );
  if (!planet) return;

  const isSource = planet.known && planet.ownerId === state.activePlayerId;
  const select = $(`#order-form select[name=${isSource ? "origin" : "destination"}]`);
  if (select.disabled || !Array.from(select.options).some(
    (option) => option.value === planet.label,
  )) return;

  select.value = planet.label;
  select.dispatchEvent(new Event("change", { bubbles: true }));
  showNotice(`Planet ${planet.label} selected as fleet ${isSource ? "source" : "destination"}.`);
});

$("#galaxy-map").addEventListener("keydown", (event) => {
  const marker = event.target.closest(".planet-marker");
  if (
    !marker
    || marker.getAttribute("aria-disabled") === "true"
    || (event.key !== "Enter" && event.key !== " ")
    || event.repeat
  ) return;
  event.preventDefault();
  marker.click();
});

$("#order-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  try {
    const nextState = await api("/api/game/orders", {
      method: "POST",
      body: JSON.stringify({
        origin: form.get("origin"),
        destination: form.get("destination"),
        ships: Number(form.get("ships")),
      }),
    });
    $("#order-form select[name=destination]").value = "";
    render(nextState);
    showNotice("Fleet order issued.");
  } catch (error) {
    showError(error);
  }
});

$("#planet-list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-event-id]");
  if (!button) return;
  const eventId = Number(button.dataset.eventId);
  if (!Number.isSafeInteger(eventId) || !Number.isInteger(state?.activePlayerId)) {
    showNotice("Unable to acknowledge this planet event.");
    return;
  }
  button.disabled = true;
  try {
    render(await api("/api/game/events/acknowledge", {
      method: "POST",
      body: JSON.stringify({ eventId, playerId: state.activePlayerId }),
    }));
    showNotice("Planet event acknowledged.");
  } catch (error) {
    button.disabled = false;
    showError(error);
  }
});

$("#end-turn").addEventListener("click", async () => {
  try {
    const nextState = await api("/api/game/end-turn", {
      method: "POST",
      body: JSON.stringify({}),
    });
    if (
      nextState.playMode === "shared_screen"
      && nextState.status === "playing"
      && nextState.activePlayerId !== state?.activePlayerId
    ) {
      showReadyHandoff(nextState);
    } else {
      render(nextState);
    }
  } catch (error) {
    showError(error);
  }
});

$("#player-name-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const result = await api("/api/game/player", {
      method: "POST",
      body: JSON.stringify({playerId: Number($("#lobby-seat").value), name: $("#player-name").value}),
    });
    sessionStorage.setItem(`gc-seat-${gameCode}`, String(result.playerId));
    sessionStorage.setItem(`gc-seat-token-${gameCode}`, result.seatToken);
    render(await api("/api/game"));
  } catch (error) { showError(error); }
});

$("#player-seat").addEventListener("change", async (event) => {
  const key = `gc-seat-${gameCode}`;
  if (event.target.value === "") sessionStorage.removeItem(key);
  else sessionStorage.setItem(key, event.target.value);
  try { render(await api("/api/game")); } catch (error) { showError(error); }
});

$("#ready-button").addEventListener("click", () => {
  if (pendingReadyState) render(pendingReadyState);
});

$("#copy-code").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(gameCode);
    showNotice("Game code copied.");
  } catch {
    showNotice(`Share this game code: ${gameCode}`);
  }
});

$("#leave-game").addEventListener("click", () => {
  clearInterval(refreshTimer);
  gameCode = "";
  state = null;
  pendingReadyState = null;
  localStorage.removeItem(STORAGE_KEY);
  sessionStorage.removeItem(READY_KEY);
  $("#app-shell").classList.remove("game-active", "handoff-mode");
  setVisible($("#game-sidebar"), false);
  setVisible($("#game-header-meta"), false);
  setVisible($("#game-panel"), false);
  setVisible($("#game-settings"), false);
  setVisible($("#home-panel"), true);
  showNotice("");
});

$("#delete-game").addEventListener("click", async () => {
  if (!confirm("Delete this game and its saved progress for everyone?")) return;
  try {
    await api("/api/game", {method: "DELETE"});
    $("#leave-game").click();
    showNotice("Game deleted.");
  } catch (error) { showError(error); }
});

$("#rename-panel").addEventListener("toggle", () => {
  if ($("#rename-panel").open) {
    $("#rename-name").value = state.players.find(player => player.id === state.viewerPlayerId)?.name || "";
  }
});

$("#rename-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const oldName = state.players.find(player => player.id === state.viewerPlayerId)?.name;
    const result = await api("/api/game/rename", {method: "POST", body: JSON.stringify({name: $("#rename-name").value})});
    const newName = result.players.find(player => player.id === result.viewerPlayerId).name;
    if (oldName) {
      const oldKey = `gc-record-${oldName.toLocaleLowerCase()}`;
      const newKey = `gc-record-${newName.toLocaleLowerCase()}`;
      const best = Math.max(Number(localStorage.getItem(oldKey) || 0), Number(localStorage.getItem(newKey) || 0));
      if (best) localStorage.setItem(newKey, String(best));
    }
    $("#rename-name").value = newName;
    $("#rename-panel").open = false;
    render(result);
    showNotice(`Your player name is now ${newName}.`);
  } catch (error) { showError(error); }
});

$("#copy-rejoin").addEventListener("click", async () => {
  const link = new URL(location.href);
  const credentials = state.playMode === "shared_screen"
    ? {game: gameCode, host: sessionStorage.getItem(`gc-host-${gameCode}`)}
    : {game: gameCode, player: String(state.viewerPlayerId), seat: sessionStorage.getItem(`gc-seat-token-${gameCode}`)};
  link.hash = new URLSearchParams(credentials).toString();
  try { await navigator.clipboard.writeText(link.href); showNotice("Private rejoin link copied. Keep it for this player on any device."); }
  catch { showNotice(`Your private rejoin link: ${link.href}`); }
});

$("#enable-notifications").addEventListener("click", async () => {
  if (localStorage.getItem("gc-turn-notifications") === "on") {
    localStorage.removeItem("gc-turn-notifications"); renderEngagement();
    showNotice("Turn notifications disabled."); return;
  }
  if (!("Notification" in window)) return;
  const permission = await Notification.requestPermission();
  if (permission === "granted") { localStorage.setItem("gc-turn-notifications", "on"); renderEngagement(); }
  showNotice(permission === "granted" ? "Turn notifications enabled while this tab is open." : "Turn notifications were not enabled.");
});

for (const [formId, endpoint, payload] of [
  ["upgrade-form", "upgrade", () => ({planet: $("#upgrade-planet").value, kind: $("#upgrade-kind").value})],
  ["chat-form", "chat", () => ({message: $("#chat-message").value, audience: $("#chat-recipient").value})],
  ["alliance-form", "alliance", () => ({playerId: Number($("#alliance-player").value)})],
]) {
  $(`#${formId}`).addEventListener("submit", async event => {
    event.preventDefault();
    try {
      render(await api(`/api/game/${endpoint}`, {method: "POST", body: JSON.stringify(payload())}));
      if (endpoint === "chat") $("#chat-message").value = "";
    } catch (error) { showError(error); }
  });
}

$("#rematch").addEventListener("click", async () => {
  try {
    const result = await api("/api/game/rematch", {method: "POST"});
    if (result.hostToken) sessionStorage.setItem(`gc-host-${result.code}`, result.hostToken);
    if (result.seatToken) {
      sessionStorage.setItem(`gc-seat-${result.code}`, String(result.playerId));
      sessionStorage.setItem(`gc-seat-token-${result.code}`, result.seatToken);
    }
    await loadGame(result.code);
  } catch (error) { showError(error); }
});

function drawReplay() {
  const frame = state.replay?.[Number($("#replay-round").value)];
  if (!frame) return;
  const planets = state.planets.map(planet => {
    const historical = frame.planets.find(p => p.label === planet.label);
    const owner = state.players.find(p => p.id === historical.ownerId);
    return {...planet, ownerId: historical.ownerId, ownerColor: owner?.color || null};
  });
  renderMap(planets, []);
  $("#replay-label").textContent = `Ownership at round ${frame.round}`;
}

$("#replay-round").addEventListener("input", () => {
  $("#replay-round").dataset.active = gameCode;
  drawReplay();
});

$("#copy-replay").addEventListener("click", async () => {
  const link = new URL(location.href); link.hash = new URLSearchParams({game: gameCode}).toString();
  try { await navigator.clipboard.writeText(link.href); showNotice("Replay link copied."); }
  catch { showNotice(link.href); }
});

$("#game-sidebar").addEventListener("click", (event) => {
  const link = event.target.closest(".sidebar-link");
  if (!link) return;
  for (const item of $("#game-sidebar").querySelectorAll(".sidebar-link")) {
    item.classList.toggle("active", item === link);
    if (item === link) {
      item.setAttribute("aria-current", "page");
    } else {
      item.removeAttribute("aria-current");
    }
  }
});

async function initialize() {
  try {
    const fragment = new URLSearchParams(location.hash.slice(1));
    const rejoinCode = fragment.get("game");
    if (rejoinCode && /^[A-Za-z0-9_-]{32}$/.test(rejoinCode)) {
      localStorage.setItem(STORAGE_KEY, rejoinCode);
      if (/^[A-Za-z0-9_-]{32}$/.test(fragment.get("host") || "")) {
        sessionStorage.setItem(`gc-host-${rejoinCode}`, fragment.get("host"));
      }
      if (fragment.has("player") && fragment.has("seat")) {
        sessionStorage.setItem(`gc-seat-${rejoinCode}`, fragment.get("player"));
        sessionStorage.setItem(`gc-seat-token-${rejoinCode}`, fragment.get("seat"));
      }
      history.replaceState(null, "", location.pathname + location.search);
    }
    const config = await api("/api/config");
    setVisible($("#access-panel"), config.requiresAccessCode);
    const savedCode = localStorage.getItem(STORAGE_KEY);
    if (config.requiresAccessCode && !getAccessCode()) return;
    if (savedCode) {
      try {
        await loadGame(savedCode);
      } catch (error) {
        if (!error.message.includes("access code")) {
          localStorage.removeItem(STORAGE_KEY);
        }
      }
    }
  } catch (error) {
    showError(error);
  }
}

initialize();
