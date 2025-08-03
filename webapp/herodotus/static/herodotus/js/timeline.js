const MILLIS_PER_HOUR = 60 * 60 * 1e3;
const MILLIS_PER_DAY = 24 * MILLIS_PER_HOUR;
const MILLIS_PER_WEEK = 7 * MILLIS_PER_DAY;
const MILLIS_PER_MONTH = 30 * MILLIS_PER_DAY;
const MILLIS_PER_YEAR = 365 * MILLIS_PER_DAY;
const MILLIS_PER_DECADE = 10 * MILLIS_PER_YEAR;
const MILLIS_PER_CENTURY = 100 * MILLIS_PER_YEAR;
class TimeGrid {
  constructor(container) {
    this.container = container;
    this.initializeGridContainers();
    this.viewport = this.getDefaultViewport();
  }
  initializeGridContainers() {
    this.gridLinesContainer = document.createElement("div");
    this.gridLinesContainer.className = "timeline-grid-lines";
    this.gridLinesContainer.style.cssText = `
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
      z-index: 1;
    `;
    this.labelsContainer = document.createElement("div");
    this.labelsContainer.className = "timeline-grid-labels";
    this.labelsContainer.style.cssText = `
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 30px;
      pointer-events: none;
      z-index: 2;
      background: linear-gradient(to bottom, rgba(255, 255, 255, 0.9), rgba(255, 255, 255, 0.7));
      border-bottom: 1px solid #e0e0e0;
    `;
    this.container.appendChild(this.gridLinesContainer);
    this.container.appendChild(this.labelsContainer);
  }
  getDefaultViewport() {
    const now = /* @__PURE__ */ new Date();
    const oneYear = 365 * 24 * 60 * 60 * 1e3;
    return {
      startDate: new Date(now.getTime() - oneYear),
      endDate: new Date(now.getTime() + oneYear),
      pixelsPerMillisecond: 1e-3,
      // 1 pixel per second
      containerWidth: this.container.offsetWidth,
      containerHeight: this.container.offsetHeight
    };
  }
  updateViewport(viewport) {
    this.viewport = viewport;
    this.renderGrid();
  }
  getZoomLevel() {
    const { pixelsPerMillisecond, endDate, startDate } = this.viewport;
    const viewPortMilliseconds = endDate.getTime() - startDate.getTime();
    if (viewPortMilliseconds < MILLIS_PER_HOUR) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "minute",
          minorUnit: "minute",
          majorInterval: 5,
          minorInterval: 1
        }
      };
    } else if (viewPortMilliseconds < MILLIS_PER_DAY) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "hour",
          minorUnit: "hour",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    } else if (viewPortMilliseconds < MILLIS_PER_WEEK) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "day",
          minorUnit: "day",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    } else if (viewPortMilliseconds < MILLIS_PER_MONTH) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "day",
          minorUnit: "day",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    } else if (viewPortMilliseconds < MILLIS_PER_YEAR) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "month",
          minorUnit: "day",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    } else if (viewPortMilliseconds < MILLIS_PER_DECADE) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "year",
          minorUnit: "month",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    } else if (viewPortMilliseconds < MILLIS_PER_CENTURY) {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "decade",
          minorUnit: "year",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    } else {
      return {
        pixelsPerMillisecond,
        gridConfig: {
          majorUnit: "century",
          minorUnit: "decade",
          majorInterval: 1,
          minorInterval: 1
        }
      };
    }
  }
  renderGrid() {
    this.clearGrid();
    console.log("rendering grid");
    const zoomLevel = this.getZoomLevel();
    const { gridConfig } = zoomLevel;
    this.renderGridLines(gridConfig.majorUnit, gridConfig.majorInterval, "major");
    this.renderGridLines(gridConfig.minorUnit, gridConfig.minorInterval, "minor");
    this.renderLabels(gridConfig.majorUnit, gridConfig.majorInterval);
    console.log("rendered");
  }
  clearGrid() {
    this.gridLinesContainer.innerHTML = "";
    this.labelsContainer.innerHTML = "";
  }
  renderGridLines(unit, interval, type) {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const timelineStart = startDate.getTime();
    let currentTime = this.getAlignedTime(startDate, unit, interval);
    while (currentTime <= endDate.getTime()) {
      const x = (currentTime - timelineStart) * pixelsPerMillisecond;
      if (x >= 0 && x <= this.viewport.containerWidth) {
        const line = document.createElement("div");
        line.className = `timeline-grid-line timeline-grid-line-${type}`;
        line.style.cssText = `
          position: absolute;
          left: ${x}px;
          top: 0;
          width: 1px;
          height: 100%;
          background-color: ${type === "major" ? "#ccc" : "#eee"};
          opacity: ${type === "major" ? "0.8" : "0.5"};
        `;
        this.gridLinesContainer.appendChild(line);
      }
      currentTime = this.getNextTime(currentTime, unit, interval);
    }
  }
  renderLabels(unit, interval) {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const timelineStart = startDate.getTime();
    let currentTime = this.getAlignedTime(startDate, unit, interval);
    while (currentTime <= endDate.getTime()) {
      const x = (currentTime - timelineStart) * pixelsPerMillisecond;
      if (x >= 0 && x <= this.viewport.containerWidth) {
        const label = document.createElement("div");
        label.className = "timeline-grid-label";
        label.style.cssText = `
          position: absolute;
          left: ${x + 4}px;
          top: 4px;
          font-size: 12px;
          font-weight: 500;
          color: #666;
          white-space: nowrap;
        `;
        label.textContent = this.formatLabel(new Date(currentTime), unit);
        this.labelsContainer.appendChild(label);
      }
      currentTime = this.getNextTime(currentTime, unit, interval);
    }
  }
  getAlignedTime(date, unit, interval) {
    const d = new Date(date);
    switch (unit) {
      case "century":
        const century = Math.floor(d.getFullYear() / 100) * 100;
        d.setFullYear(Math.floor(century / interval) * interval);
        d.setMonth(0, 1);
        d.setHours(0, 0, 0, 0);
        break;
      case "decade":
        const decade = Math.floor(d.getFullYear() / 10) * 10;
        d.setFullYear(Math.floor(decade / interval) * interval);
        d.setMonth(0, 1);
        d.setHours(0, 0, 0, 0);
        break;
      case "year":
        d.setFullYear(Math.floor(d.getFullYear() / interval) * interval);
        d.setMonth(0, 1);
        d.setHours(0, 0, 0, 0);
        break;
      case "month":
        d.setDate(1);
        d.setHours(0, 0, 0, 0);
        break;
      case "day":
        d.setHours(0, 0, 0, 0);
        break;
      case "hour":
        d.setMinutes(0, 0, 0);
        break;
      case "minute":
        d.setSeconds(0, 0);
        break;
    }
    return d.getTime();
  }
  getNextTime(currentTime, unit, interval) {
    const date = new Date(currentTime);
    switch (unit) {
      case "century":
        date.setFullYear(date.getFullYear() + interval * 100);
        break;
      case "decade":
        date.setFullYear(date.getFullYear() + interval * 10);
        break;
      case "year":
        date.setFullYear(date.getFullYear() + interval);
        break;
      case "month":
        date.setMonth(date.getMonth() + interval);
        break;
      case "day":
        date.setDate(date.getDate() + interval);
        break;
      case "hour":
        date.setHours(date.getHours() + interval);
        break;
      case "minute":
        date.setMinutes(date.getMinutes() + interval);
        break;
    }
    return date.getTime();
  }
  formatLabel(date, unit) {
    const locale = "en-GB";
    switch (unit) {
      case "century":
        const century = Math.floor(date.getFullYear() / 100) + 1;
        return `${century}${this.getOrdinalSuffix(century)} century`;
      case "decade":
        return `${date.getFullYear()}s`;
      case "year":
        return date.getFullYear().toString();
      case "month":
        return date.toLocaleDateString(locale, { year: "numeric", month: "short" });
      case "day":
        return date.toLocaleDateString(locale, { month: "short", day: "numeric" });
      case "hour":
        return date.toLocaleTimeString(locale, {
          hour: "2-digit"
        });
      default:
        return date.toLocaleTimeString(locale, {
          minute: "2-digit"
        });
    }
  }
  getOrdinalSuffix(num) {
    const j = num % 10;
    const k = num % 100;
    if (j == 1 && k != 11) {
      return "st";
    }
    if (j == 2 && k != 12) {
      return "nd";
    }
    if (j == 3 && k != 13) {
      return "rd";
    }
    return "th";
  }
  getShowEventDetails() {
    return this.getZoomLevel().showEventDetails;
  }
}
class EventRenderer {
  constructor(container, viewport, handlers) {
    this.trackHeight = 8;
    this.events = [];
    this.eventElements = /* @__PURE__ */ new Map();
    this.container = container;
    this.viewport = viewport;
    this.onEventClick = handlers == null ? void 0 : handlers.onEventClick;
    this.onEventDoubleClick = handlers == null ? void 0 : handlers.onEventDoubleClick;
    this.initializeEventsContainer();
  }
  initializeEventsContainer() {
    this.eventsContainer = document.createElement("div");
    this.eventsContainer.className = "timeline-events";
    this.eventsContainer.style.cssText = `
      position: absolute;
      top: 40px; /* Leave space for grid labels */
      left: 0;
      width: 100%;
      height: calc(100% - 40px);
      z-index: 3;
    `;
    this.container.appendChild(this.eventsContainer);
  }
  updateViewport(viewport) {
    this.viewport = viewport;
    this.renderEvents();
  }
  setEvents(events) {
    this.events = events;
    this.renderEvents();
  }
  addEvent(event) {
    this.events.push(event);
    this.renderEvent(event);
  }
  updateEvent(updatedEvent) {
    const index = this.events.findIndex((e) => e.id === updatedEvent.id);
    if (index !== -1) {
      this.events[index] = updatedEvent;
      this.removeEventElement(updatedEvent.id);
      this.renderEvent(updatedEvent);
    }
  }
  removeEvent(eventId) {
    this.events = this.events.filter((e) => e.id !== eventId);
    this.removeEventElement(eventId);
  }
  removeEventElement(eventId) {
    const element = this.eventElements.get(eventId);
    if (element) {
      element.remove();
      this.eventElements.delete(eventId);
    }
  }
  renderEvents() {
    this.eventsContainer.innerHTML = "";
    this.eventElements.clear();
    const positions = this.calculateEventPositions();
    positions.forEach((position) => {
      if (this.isPositionVisible(position)) {
        this.renderEventAtPosition(position);
      }
    });
  }
  renderEvent(event) {
    const position = this.calculateEventPosition(event);
    if (position && this.isPositionVisible(position)) {
      this.renderEventAtPosition(position);
    }
  }
  calculateEventPositions() {
    const positions = [];
    const eventHeight = this.trackHeight;
    const eventMargin = 4;
    const tracks = [];
    const sortedEvents = [...this.events].sort(
      (a, b) => new Date(a.start_timestamp).getTime() - new Date(b.start_timestamp).getTime()
    );
    sortedEvents.forEach((event) => {
      const startTime = new Date(event.start_timestamp).getTime();
      const endTime = new Date(event.end_timestamp).getTime();
      const x = this.timeToPixel(startTime);
      const width = this.timeToPixel(endTime) - x;
      let trackIndex = 0;
      while (trackIndex < tracks.length && tracks[trackIndex].endTime > startTime) {
        trackIndex++;
      }
      const y = trackIndex * (eventHeight + eventMargin);
      if (trackIndex < tracks.length) {
        tracks[trackIndex] = { endTime, y };
      } else {
        tracks.push({ endTime, y });
      }
      positions.push({
        x,
        y,
        width,
        height: eventHeight,
        event
      });
    });
    return positions;
  }
  calculateEventPosition(event) {
    const startTime = new Date(event.start_timestamp).getTime();
    const endTime = new Date(event.end_timestamp).getTime();
    const x = this.timeToPixel(startTime);
    const width = this.timeToPixel(endTime) - x;
    const height = this.trackHeight;
    return {
      x,
      y: 0,
      // Y position would need to be calculated considering other events
      width,
      height,
      event
    };
  }
  timeToPixel(timestamp) {
    const { startDate, pixelsPerMillisecond } = this.viewport;
    return (timestamp - startDate.getTime()) * pixelsPerMillisecond;
  }
  isPositionVisible(position) {
    const { containerWidth } = this.viewport;
    return position.x < containerWidth && position.x + position.width > 0;
  }
  renderEventAtPosition(position) {
    const { event, width } = position;
    var element;
    if (width < 2) {
      return;
    } else if (width < 8) {
      element = this.renderEventAsPoint(position);
    } else {
      element = this.renderEventAsLine(position);
    }
    this.addEventListeners(element, event);
    this.eventsContainer.appendChild(element);
    this.eventElements.set(event.id, element);
  }
  renderEventAsPoint(position) {
    const { event, x, y, width, height } = position;
    const element = document.createElement("div");
    element.className = `timeline-event`;
    element.style.cssText = `
      position: absolute;
      left: ${x}px;
      top: ${y}px;
      width: ${width}px;
      height: ${height}px;
      cursor: pointer;
      transition: transform 0.2s ease;
    `;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.style.cssText = `
      width: 100%;
      height: 100%;
      overflow: visible;
      vertical-align: top;
    `;
    const color = "#383b3eff";
    const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    circle.setAttribute("cx", (width / 2).toString());
    circle.setAttribute("cy", (height / 2).toString());
    circle.setAttribute("r", (width / 2).toString());
    circle.setAttribute("fill", color);
    svg.appendChild(circle);
    element.appendChild(svg);
    element.title = `${event.title}
${event.description || ""}`;
    return element;
  }
  renderEventAsLine(position) {
    const { event, x, y, width, height } = position;
    const element = document.createElement("div");
    element.className = `timeline-event`;
    element.style.cssText = `
      position: absolute;
      left: ${x}px;
      top: ${y}px;
      width: ${width}px;
      height: ${height}px;
      cursor: pointer;
    `;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.style.cssText = `
      width: 100%;
      height: 100%;
      overflow: visible;
      vertical-align: top;
    `;
    const lineThickness = 1;
    const sideLineHeight = 10;
    const color = "#383b3eff";
    const hoverColor = "#d44540ff";
    const startLine = document.createElementNS("http://www.w3.org/2000/svg", "line");
    startLine.setAttribute("x1", (lineThickness / 2).toString());
    startLine.setAttribute("y1", ((height - sideLineHeight) / 2).toString());
    startLine.setAttribute("x2", (lineThickness / 2).toString());
    startLine.setAttribute("y2", ((height + sideLineHeight) / 2).toString());
    startLine.setAttribute("stroke", color);
    startLine.setAttribute("stroke-width", lineThickness.toString());
    startLine.setAttribute("stroke-linecap", "butt");
    const endLine = document.createElementNS("http://www.w3.org/2000/svg", "line");
    endLine.setAttribute("x1", (width - lineThickness / 2).toString());
    endLine.setAttribute("y1", ((height - sideLineHeight) / 2).toString());
    endLine.setAttribute("x2", (width - lineThickness / 2).toString());
    endLine.setAttribute("y2", ((height + sideLineHeight) / 2).toString());
    endLine.setAttribute("stroke", color);
    endLine.setAttribute("stroke-width", lineThickness.toString());
    endLine.setAttribute("stroke-linecap", "butt");
    const centerY = height / 2;
    const horizontalLine = document.createElementNS("http://www.w3.org/2000/svg", "line");
    horizontalLine.setAttribute("x1", "0");
    horizontalLine.setAttribute("y1", centerY.toString());
    horizontalLine.setAttribute("x2", width.toString());
    horizontalLine.setAttribute("y2", centerY.toString());
    horizontalLine.setAttribute("stroke", color);
    horizontalLine.setAttribute("stroke-width", lineThickness.toString());
    horizontalLine.setAttribute("stroke-linecap", "butt");
    svg.appendChild(startLine);
    svg.appendChild(horizontalLine);
    svg.appendChild(endLine);
    element.appendChild(svg);
    element.addEventListener("mouseenter", () => {
      startLine.setAttribute("stroke", hoverColor);
      endLine.setAttribute("stroke", hoverColor);
      horizontalLine.setAttribute("stroke", hoverColor);
    });
    element.addEventListener("mouseleave", () => {
      startLine.setAttribute("stroke", color);
      endLine.setAttribute("stroke", color);
      horizontalLine.setAttribute("stroke", color);
    });
    element.title = `${event.title}
${event.description || ""}`;
    return element;
  }
  addEventListeners(element, event) {
    let clickTimeout;
    element.addEventListener("click", (e) => {
      var _a;
      e.stopPropagation();
      if (clickTimeout) {
        clearTimeout(clickTimeout);
        clickTimeout = void 0;
        (_a = this.onEventDoubleClick) == null ? void 0 : _a.call(this, event);
      } else {
        clickTimeout = window.setTimeout(() => {
          var _a2;
          clickTimeout = void 0;
          (_a2 = this.onEventClick) == null ? void 0 : _a2.call(this, event);
        }, 300);
      }
    });
  }
  getEventsContainer() {
    return this.eventsContainer;
  }
}
class ApiClient {
  constructor(baseUrl = "/herodotus/api") {
    this.baseUrl = baseUrl;
    this.csrfToken = this.getCSRFToken();
  }
  getCSRFToken() {
    const cookie = document.cookie.split("; ").find((row) => row.startsWith("csrftoken="));
    if (cookie) {
      return cookie.split("=")[1];
    }
    const metaToken = document.querySelector('meta[name="csrf-token"]');
    if (metaToken) {
      return metaToken.content;
    }
    const hiddenInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (hiddenInput) {
      return hiddenInput.value;
    }
    console.warn("CSRF token not found");
    return "";
  }
  async request(url, options = {}) {
    const defaultHeaders = {
      "Content-Type": "application/json"
    };
    if (this.csrfToken) {
      defaultHeaders["X-CSRFToken"] = this.csrfToken;
    }
    const config = {
      ...options,
      headers: {
        ...defaultHeaders,
        ...options.headers
      },
      credentials: "same-origin"
      // Include Django session cookies
    };
    try {
      const response = await fetch(`${this.baseUrl}${url}`, config);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({
          detail: `HTTP ${response.status}: ${response.statusText}`
        }));
        throw new Error(errorData.detail || "API request failed");
      }
      return await response.json();
    } catch (error) {
      console.error("API request failed:", error);
      throw error;
    }
  }
  async getEvents(params) {
    const searchParams = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, value]) => {
        if (value !== void 0) {
          searchParams.append(key, value.toString());
        }
      });
    }
    const query = searchParams.toString();
    const url = `/events/${query ? `?${query}` : ""}`;
    return this.request(url);
  }
  async getEvent(id) {
    return this.request(`/events/${id}/`);
  }
  async createEvent(eventData) {
    return this.request("/events/", {
      method: "POST",
      body: JSON.stringify(eventData)
    });
  }
  async updateEvent(id, eventData) {
    return this.request(`/events/${id}/`, {
      method: "PUT",
      body: JSON.stringify(eventData)
    });
  }
  async deleteEvent(id) {
    await this.request(`/events/${id}/`, {
      method: "DELETE"
    });
  }
  /**
   * Get events for a specific time range (viewport query)
   */
  async getEventsInRange(startDate, endDate) {
    const start_date = startDate.toISOString();
    const end_date = endDate.toISOString();
    console.log(`Fetching events from ${start_date} to ${end_date}`);
    const response = await this.getEvents({
      start_date,
      end_date,
      ordering: "start_timestamp"
    });
    console.log(`Retrieved ${response.results.length} events`);
    return response.results;
  }
}
class TimelineContainer {
  // Very zoomed in
  constructor(container, handlers) {
    this.isPanning = false;
    this.lastPanX = 0;
    this.panStartX = 0;
    this.DEBOUNCE_DELAY = 300;
    this.minZoom = 1e-15;
    this.maxZoom = 10;
    this.container = container;
    this.onViewportChange = handlers == null ? void 0 : handlers.onViewportChange;
    this.onEventClick = handlers == null ? void 0 : handlers.onEventClick;
    this.onEventDoubleClick = handlers == null ? void 0 : handlers.onEventDoubleClick;
    this.apiClient = new ApiClient();
    this.viewport = this.createInitialViewport();
    this.initializeContainer();
    this.initializeComponents();
    this.setupEventListeners();
    this.loadInitialEvents();
  }
  createInitialViewport() {
    const now = /* @__PURE__ */ new Date();
    const oneYear = 365 * 24 * 60 * 60 * 1e3;
    const containerWidth = this.container.offsetWidth || 800;
    const timeRange = 2 * oneYear;
    return {
      startDate: new Date(now.getTime() - oneYear),
      endDate: new Date(now.getTime() + oneYear),
      pixelsPerMillisecond: containerWidth / timeRange,
      containerWidth,
      containerHeight: this.container.offsetHeight || 600
    };
  }
  initializeContainer() {
    this.container.style.cssText = `
      position: relative;
      width: 100%;
      height: 600px;
      overflow: hidden;
      background: #fafafa;
      border: 1px solid #e0e0e0;
      cursor: grab;
      user-select: none;
    `;
    const loadingIndicator = document.createElement("div");
    loadingIndicator.className = "timeline-loading";
    loadingIndicator.style.cssText = `
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      color: #666;
      font-size: 14px;
      z-index: 10;
    `;
    loadingIndicator.textContent = "Loading timeline...";
    this.container.appendChild(loadingIndicator);
  }
  initializeComponents() {
    this.timeGrid = new TimeGrid(this.container);
    this.eventRenderer = new EventRenderer(this.container, this.viewport, {
      onEventClick: this.onEventClick,
      onEventDoubleClick: this.onEventDoubleClick
    });
    this.updateComponents();
  }
  setupEventListeners() {
    this.container.addEventListener("wheel", this.handleWheel.bind(this), { passive: false });
    this.container.addEventListener("mousedown", this.handleMouseDown.bind(this));
    this.container.addEventListener("mousemove", this.handleMouseMove.bind(this));
    this.container.addEventListener("mouseup", this.handleMouseUp.bind(this));
    this.container.addEventListener("mouseleave", this.handleMouseUp.bind(this));
    this.container.addEventListener("touchstart", this.handleTouchStart.bind(this), { passive: false });
    this.container.addEventListener("touchmove", this.handleTouchMove.bind(this), { passive: false });
    this.container.addEventListener("touchend", this.handleTouchEnd.bind(this));
    document.addEventListener("keydown", this.handleKeyDown.bind(this));
    window.addEventListener("resize", this.handleResize.bind(this));
    this.container.addEventListener("contextmenu", this.handleContextMenu.bind(this));
  }
  handleWheel(event) {
    event.preventDefault();
    const zoomFactor = event.deltaY > 0 ? 0.95 : 1.05;
    const mouseX = event.offsetX;
    this.zoomAtPoint(zoomFactor, mouseX);
  }
  zoomAtPoint(factor, centerX) {
    const { startDate, endDate, pixelsPerMillisecond, containerWidth } = this.viewport;
    const timelineStart = startDate.getTime();
    const centerTime = timelineStart + centerX / pixelsPerMillisecond;
    const currentTimeRange = endDate.getTime() - startDate.getTime();
    const newTimeRange = currentTimeRange / factor;
    const newPixelsPerMs = containerWidth / newTimeRange;
    const clampedPixelsPerMs = Math.max(this.minZoom, Math.min(this.maxZoom, newPixelsPerMs));
    if (clampedPixelsPerMs === pixelsPerMillisecond) return;
    const finalTimeRange = containerWidth / clampedPixelsPerMs;
    const centerRatio = centerX / containerWidth;
    const newStartTime = centerTime - finalTimeRange * centerRatio;
    const newEndTime = newStartTime + finalTimeRange;
    this.updateViewport({
      ...this.viewport,
      startDate: new Date(newStartTime),
      endDate: new Date(newEndTime),
      pixelsPerMillisecond: clampedPixelsPerMs
    });
  }
  handleMouseDown(event) {
    if (event.button !== 0) return;
    this.isPanning = true;
    this.panStartX = event.clientX;
    this.lastPanX = event.clientX;
    this.container.style.cursor = "grabbing";
    event.preventDefault();
  }
  handleMouseMove(event) {
    if (!this.isPanning) return;
    const deltaX = event.clientX - this.lastPanX;
    this.panBy(-deltaX);
    this.lastPanX = event.clientX;
  }
  handleMouseUp() {
    if (!this.isPanning) return;
    this.isPanning = false;
    this.container.style.cursor = "grab";
  }
  handleTouchStart(event) {
    if (event.touches.length !== 1) return;
    event.preventDefault();
    const touch = event.touches[0];
    this.isPanning = true;
    this.panStartX = touch.clientX;
    this.lastPanX = touch.clientX;
  }
  handleTouchMove(event) {
    if (!this.isPanning || event.touches.length !== 1) return;
    event.preventDefault();
    const touch = event.touches[0];
    const deltaX = touch.clientX - this.lastPanX;
    this.panBy(-deltaX);
    this.lastPanX = touch.clientX;
  }
  handleTouchEnd() {
    this.isPanning = false;
  }
  handleKeyDown(event) {
    const { containerWidth } = this.viewport;
    const panAmount = containerWidth * 0.1;
    switch (event.key) {
      case "ArrowLeft":
        event.preventDefault();
        this.panBy(-panAmount);
        break;
      case "ArrowRight":
        event.preventDefault();
        this.panBy(panAmount);
        break;
      case "+":
      case "=":
        event.preventDefault();
        this.zoomAtPoint(1.2, containerWidth / 2);
        break;
      case "-":
        event.preventDefault();
        this.zoomAtPoint(0.8, containerWidth / 2);
        break;
    }
  }
  handleResize() {
    const newWidth = this.container.offsetWidth;
    const newHeight = this.container.offsetHeight;
    this.updateViewport({
      ...this.viewport,
      containerWidth: newWidth,
      containerHeight: newHeight
    });
  }
  handleContextMenu(event) {
    event.preventDefault();
    const clickX = event.offsetX;
    const { startDate, pixelsPerMillisecond } = this.viewport;
    const clickTime = new Date(startDate.getTime() + clickX / pixelsPerMillisecond);
    this.container.dispatchEvent(new CustomEvent("addEventAt", {
      detail: { time: clickTime, x: clickX, y: event.offsetY }
    }));
  }
  panBy(deltaPixels) {
    const { startDate, endDate, pixelsPerMillisecond } = this.viewport;
    const deltaTime = deltaPixels / pixelsPerMillisecond;
    const newStartTime = startDate.getTime() + deltaTime;
    const newEndTime = endDate.getTime() + deltaTime;
    this.updateViewport({
      ...this.viewport,
      startDate: new Date(newStartTime),
      endDate: new Date(newEndTime)
    });
  }
  updateViewport(newViewport) {
    var _a;
    this.viewport = newViewport;
    this.updateComponents();
    (_a = this.onViewportChange) == null ? void 0 : _a.call(this, this.viewport);
    this.debouncedLoadEvents();
  }
  updateComponents() {
    this.timeGrid.updateViewport(this.viewport);
    this.eventRenderer.updateViewport(this.viewport);
  }
  async loadInitialEvents() {
    try {
      console.log("Loading initial events...");
      await this.loadEventsForViewport();
      console.log("Events loaded successfully");
      const loadingIndicator = this.container.querySelector(".timeline-loading");
      if (loadingIndicator) {
        loadingIndicator.remove();
        console.log("Loading indicator removed");
      } else {
        console.warn("Loading indicator not found");
      }
    } catch (error) {
      console.error("Failed to load initial events:", error);
      this.showError("Failed to load timeline events");
      const loadingIndicator = this.container.querySelector(".timeline-loading");
      loadingIndicator == null ? void 0 : loadingIndicator.remove();
    }
  }
  async loadEventsForViewport() {
    try {
      const events = await this.apiClient.getEventsInRange(
        this.viewport.startDate,
        this.viewport.endDate
      );
      this.eventRenderer.setEvents(events);
    } catch (error) {
      console.error("Failed to load events for viewport:", error);
    }
  }
  debouncedLoadEvents() {
    if (this.apiLoadTimeout) {
      clearTimeout(this.apiLoadTimeout);
    }
    this.apiLoadTimeout = window.setTimeout(() => {
      this.loadEventsForViewport();
      this.apiLoadTimeout = void 0;
    }, this.DEBOUNCE_DELAY);
  }
  showError(message) {
    const errorIndicator = document.createElement("div");
    errorIndicator.className = "timeline-error";
    errorIndicator.style.cssText = `
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      color: #d32f2f;
      font-size: 14px;
      text-align: center;
      z-index: 10;
    `;
    errorIndicator.textContent = message;
    this.container.appendChild(errorIndicator);
    setTimeout(() => errorIndicator.remove(), 5e3);
  }
  // Public API methods
  goToToday() {
    const now = /* @__PURE__ */ new Date();
    const oneDay = 24 * 60 * 60 * 1e3;
    const timeRange = 2 * oneDay;
    const pixelsPerMs = this.viewport.containerWidth / timeRange;
    this.updateViewport({
      ...this.viewport,
      startDate: new Date(now.getTime() - oneDay),
      endDate: new Date(now.getTime() + oneDay),
      pixelsPerMillisecond: Math.max(this.minZoom, Math.min(this.maxZoom, pixelsPerMs))
    });
  }
  goToDateRange(startDate, endDate) {
    const timeRange = endDate.getTime() - startDate.getTime();
    const pixelsPerMs = this.viewport.containerWidth / timeRange;
    this.updateViewport({
      ...this.viewport,
      startDate,
      endDate,
      pixelsPerMillisecond: Math.max(this.minZoom, Math.min(this.maxZoom, pixelsPerMs))
    });
  }
  addEvent(event) {
    this.eventRenderer.addEvent(event);
  }
  updateEvent(event) {
    this.eventRenderer.updateEvent(event);
  }
  removeEvent(eventId) {
    this.eventRenderer.removeEvent(eventId);
  }
  getViewport() {
    return { ...this.viewport };
  }
  getApiClient() {
    return this.apiClient;
  }
  destroy() {
    if (this.apiLoadTimeout) {
      clearTimeout(this.apiLoadTimeout);
      this.apiLoadTimeout = void 0;
    }
    this.container.removeEventListener("wheel", this.handleWheel.bind(this));
    this.container.innerHTML = "";
  }
}
class TimelineApp {
  constructor() {
    this.timeline = null;
    this.container = null;
    this.init();
  }
  init() {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => this.setupTimeline());
    } else {
      this.setupTimeline();
    }
  }
  setupTimeline() {
    this.container = document.getElementById("timeline-container");
    if (!this.container) {
      console.error('Timeline container not found. Make sure element with id="timeline-container" exists.');
      return;
    }
    this.timeline = new TimelineContainer(this.container, {
      onViewportChange: (viewport) => {
        console.log("Viewport changed:", viewport);
      },
      onEventClick: (event) => {
        console.log("Event clicked:", event);
        this.showEventDetails(event);
      },
      onEventDoubleClick: (event) => {
        console.log("Event double-clicked:", event);
        this.editEvent(event);
      }
    });
    this.setupCustomEvents();
    this.setupControls();
    console.log("Timeline initialized successfully");
  }
  setupCustomEvents() {
    if (!this.container || !this.timeline) return;
    this.container.addEventListener("addEventAt", (event) => {
      const { time } = event.detail;
      this.showAddEventDialog(time);
    });
  }
  setupControls() {
    this.addNavigationControls();
    this.addZoomControls();
  }
  addNavigationControls() {
    const controlsContainer = document.createElement("div");
    controlsContainer.className = "timeline-controls";
    controlsContainer.style.cssText = `
      position: absolute;
      top: 10px;
      right: 10px;
      display: flex;
      gap: 8px;
      z-index: 100;
    `;
    const todayButton = this.createControlButton("Today", () => {
      var _a;
      (_a = this.timeline) == null ? void 0 : _a.goToToday();
    });
    const addButton = this.createControlButton("+ Add Event", () => {
      this.showAddEventDialog();
    });
    controlsContainer.appendChild(todayButton);
    controlsContainer.appendChild(addButton);
    if (this.container) {
      this.container.appendChild(controlsContainer);
    }
  }
  addZoomControls() {
    const zoomContainer = document.createElement("div");
    zoomContainer.className = "timeline-zoom-controls";
    zoomContainer.style.cssText = `
      position: absolute;
      bottom: 10px;
      right: 10px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      z-index: 100;
    `;
    const zoomInButton = this.createControlButton("+", () => {
      console.log("Zoom in requested");
    });
    zoomInButton.style.width = "32px";
    zoomInButton.style.height = "32px";
    const zoomOutButton = this.createControlButton("−", () => {
      console.log("Zoom out requested");
    });
    zoomOutButton.style.width = "32px";
    zoomOutButton.style.height = "32px";
    zoomContainer.appendChild(zoomInButton);
    zoomContainer.appendChild(zoomOutButton);
    if (this.container) {
      this.container.appendChild(zoomContainer);
    }
  }
  createControlButton(text, onClick) {
    const button = document.createElement("button");
    button.textContent = text;
    button.style.cssText = `
      background: white;
      border: 1px solid #ccc;
      padding: 6px 12px;
      font-size: 12px;
      cursor: pointer;
    `;
    button.addEventListener("mouseenter", () => {
      button.style.backgroundColor = "#f5f5f5";
    });
    button.addEventListener("mouseleave", () => {
      button.style.backgroundColor = "white";
    });
    button.addEventListener("click", onClick);
    return button;
  }
  showEventDetails(event) {
    const modal = this.createModal(`
      <h3>${this.escapeHtml(event.title)}</h3>
      <p><strong>Description:</strong> ${this.escapeHtml(event.description) || "No description"}</p>
      <p><strong>Start:</strong> ${new Date(event.start_timestamp).toLocaleString()}</p>
      <p><strong>End:</strong> ${new Date(event.end_timestamp).toLocaleString()}</p>
      <div style="margin-top: 16px; display: flex; gap: 8px;">
        <button onclick="this.closest('.timeline-modal').remove()" 
                style="padding: 6px 12px; background: #f5f5f5; border: 1px solid #ccc;  cursor: pointer;">
          Close
        </button>
        <button onclick="window.timelineApp.editEvent(${event.id}); this.closest('.timeline-modal').remove()" 
                style="padding: 6px 12px; background: #4a90e2; color: white; border: 1px solid #4a90e2;  cursor: pointer;">
          Edit
        </button>
        <button onclick="window.timelineApp.deleteEvent(${event.id}); this.closest('.timeline-modal').remove()" 
                style="padding: 6px 12px; background: #dc3545; color: white; border: 1px solid #dc3545;  cursor: pointer;">
          Delete
        </button>
      </div>
    `);
    document.body.appendChild(modal);
  }
  showAddEventDialog(defaultTime) {
    const now = defaultTime || /* @__PURE__ */ new Date();
    const endTime = new Date(now.getTime() + 60 * 60 * 1e3);
    const modal = this.createModal(`
      <h3>Add New Event</h3>
      <form id="add-event-form" style="display: flex; flex-direction: column; gap: 12px;">
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Title:</label>
          <input type="text" name="title" required 
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; ">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Description:</label>
          <textarea name="description" rows="3"
                    style="width: 100%; padding: 6px; border: 1px solid #ccc;  resize: vertical;"></textarea>
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Start Time:</label>
          <input type="datetime-local" name="start_timestamp" required
                 value="${this.formatDatetimeLocal(now)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc; ">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">End Time:</label>
          <input type="datetime-local" name="end_timestamp" required
                 value="${this.formatDatetimeLocal(endTime)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc;">
        </div>
        <div style="display: flex; gap: 8px; margin-top: 8px;">
          <button type="button" onclick="this.closest('.timeline-modal').remove()" 
                  style="padding: 8px 16px; background: #f5f5f5; border: 1px solid #ccc; cursor: pointer;">
            Cancel
          </button>
          <button type="submit" 
                  style="padding: 8px 16px; background: #4a90e2; color: white; border: 1px solid #4a90e2; cursor: pointer;">
            Add Event
          </button>
        </div>
      </form>
    `);
    const form = modal.querySelector("#add-event-form");
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      this.handleAddEvent(form);
      modal.remove();
    });
    document.body.appendChild(modal);
    const titleInput = modal.querySelector('input[name="title"]');
    titleInput.focus();
  }
  async editEvent(eventOrId) {
    var _a;
    let event;
    if (typeof eventOrId === "number") {
      try {
        event = await ((_a = this.timeline) == null ? void 0 : _a.getApiClient().getEvent(eventOrId));
      } catch (error) {
        console.error("Failed to load event:", error);
        this.showToast("Failed to load event data", "error");
        return;
      }
    } else {
      event = eventOrId;
    }
    const startDate = new Date(event.start_timestamp);
    const endDate = new Date(event.end_timestamp);
    const modal = this.createModal(`
      <h3>Edit Event</h3>
      <form id="edit-event-form" style="display: flex; flex-direction: column; gap: 12px;">
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Title:</label>
          <input type="text" name="title" required value="${this.escapeHtml(event.title)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc;">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Description:</label>
          <textarea name="description" rows="3"
                    style="width: 100%; padding: 6px; border: 1px solid #ccc; resize: vertical;">${this.escapeHtml(event.description)}</textarea>
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">Start Time:</label>
          <input type="datetime-local" name="start_timestamp" required
                 value="${this.formatDatetimeLocal(startDate)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc;">
        </div>
        <div>
          <label style="display: block; margin-bottom: 4px; font-weight: 500;">End Time:</label>
          <input type="datetime-local" name="end_timestamp" required
                 value="${this.formatDatetimeLocal(endDate)}"
                 style="width: 100%; padding: 6px; border: 1px solid #ccc;">
        </div>
        <div style="display: flex; gap: 8px; margin-top: 8px;">
          <button type="button" onclick="this.closest('.timeline-modal').remove()" 
                  style="padding: 8px 16px; background: #f5f5f5; border: 1px solid #ccc;  cursor: pointer;">
            Cancel
          </button>
          <button type="submit" 
                  style="padding: 8px 16px; background: #28a745; color: white; border: 1px solid #28a745; cursor: pointer;">
            Save Changes
          </button>
        </div>
      </form>
    `);
    const form = modal.querySelector("#edit-event-form");
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      this.handleEditEvent(event.id, form);
      modal.remove();
    });
    document.body.appendChild(modal);
    const titleInput = modal.querySelector('input[name="title"]');
    titleInput.focus();
    titleInput.select();
  }
  async handleAddEvent(form) {
    var _a, _b;
    const formData = new FormData(form);
    const eventData = {
      title: formData.get("title"),
      description: formData.get("description"),
      start_timestamp: new Date(formData.get("start_timestamp")).toISOString(),
      end_timestamp: new Date(formData.get("end_timestamp")).toISOString()
    };
    try {
      this.showToast("Creating event...", "info");
      const newEvent = await ((_a = this.timeline) == null ? void 0 : _a.getApiClient().createEvent(eventData));
      if (newEvent) {
        (_b = this.timeline) == null ? void 0 : _b.addEvent(newEvent);
        this.showToast("Event created successfully!", "success");
      }
    } catch (error) {
      console.error("Failed to create event:", error);
      this.showToast(`Failed to create event: ${error.message}`, "error");
    }
  }
  async handleEditEvent(eventId, form) {
    var _a, _b;
    const formData = new FormData(form);
    const eventData = {
      title: formData.get("title"),
      description: formData.get("description"),
      start_timestamp: new Date(formData.get("start_timestamp")).toISOString(),
      end_timestamp: new Date(formData.get("end_timestamp")).toISOString()
    };
    try {
      this.showToast("Updating event...", "info");
      const updatedEvent = await ((_a = this.timeline) == null ? void 0 : _a.getApiClient().updateEvent(eventId, eventData));
      if (updatedEvent) {
        (_b = this.timeline) == null ? void 0 : _b.updateEvent(updatedEvent);
        this.showToast("Event updated successfully!", "success");
      }
    } catch (error) {
      console.error("Failed to update event:", error);
      this.showToast(`Failed to update event: ${error.message}`, "error");
    }
  }
  async deleteEvent(eventId) {
    var _a, _b;
    const confirmed = await this.showConfirmationDialog(
      "Delete Event",
      "Are you sure you want to delete this event? This action cannot be undone.",
      "Delete",
      "danger"
    );
    if (!confirmed) {
      return;
    }
    try {
      this.showToast("Deleting event...", "info");
      await ((_a = this.timeline) == null ? void 0 : _a.getApiClient().deleteEvent(eventId));
      (_b = this.timeline) == null ? void 0 : _b.removeEvent(eventId);
      this.showToast("Event deleted successfully!", "success");
    } catch (error) {
      console.error("Failed to delete event:", error);
      this.showToast(`Failed to delete event: ${error.message}`, "error");
    }
  }
  createModal(content) {
    const modal = document.createElement("div");
    modal.className = "timeline-modal";
    modal.style.cssText = `
      position: fixed;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      background: rgba(0, 0, 0, 0.5);
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 1000;
    `;
    const modalContent = document.createElement("div");
    modalContent.style.cssText = `
      background: white;
      padding: 24px;
      max-width: 500px;
      width: 90%;
      max-height: 80%;
      overflow-y: auto;
    `;
    modalContent.innerHTML = content;
    modal.appendChild(modalContent);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) {
        modal.remove();
      }
    });
    const escapeHandler = (e) => {
      if (e.key === "Escape") {
        modal.remove();
        document.removeEventListener("keydown", escapeHandler);
      }
    };
    document.addEventListener("keydown", escapeHandler);
    return modal;
  }
  formatDatetimeLocal(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    const hours = String(date.getHours()).padStart(2, "0");
    const minutes = String(date.getMinutes()).padStart(2, "0");
    return `${year}-${month}-${day}T${hours}:${minutes}`;
  }
  escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }
  showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = "timeline-toast";
    const bgColor = type === "success" ? "#28a745" : type === "error" ? "#dc3545" : "#17a2b8";
    toast.style.cssText = `
      position: fixed;
      top: 20px;
      right: 20px;
      background: ${bgColor};
      color: white;
      padding: 12px 20px;
      z-index: 2000;
      font-size: 14px;
      max-width: 300px;
      opacity: 0;
      transform: translateX(100%);
      transition: all 0.3s ease;
    `;
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "1";
      toast.style.transform = "translateX(0)";
    }, 10);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(100%)";
      setTimeout(() => toast.remove(), 300);
    }, 3e3);
  }
  showConfirmationDialog(title, message, confirmText = "Confirm", type = "info") {
    return new Promise((resolve) => {
      const confirmBgColor = type === "danger" ? "#dc3545" : type === "warning" ? "#ffc107" : "#17a2b8";
      const confirmTextColor = type === "warning" ? "#000" : "#fff";
      const modal = this.createModal(`
        <h3>${this.escapeHtml(title)}</h3>
        <p style="margin: 16px 0; line-height: 1.4;">${this.escapeHtml(message)}</p>
        <div style="display: flex; gap: 8px; margin-top: 20px; justify-content: flex-end;">
          <button type="button" class="cancel-btn"
                  style="padding: 8px 16px; background: #f5f5f5; border: 1px solid #ccc;  cursor: pointer;">
            Cancel
          </button>
          <button type="button" class="confirm-btn"
                  style="padding: 8px 16px; background: ${confirmBgColor}; color: ${confirmTextColor}; border: 1px solid ${confirmBgColor};  cursor: pointer;">
            ${this.escapeHtml(confirmText)}
          </button>
        </div>
      `);
      const cancelBtn = modal.querySelector(".cancel-btn");
      const confirmBtn = modal.querySelector(".confirm-btn");
      const cleanup = () => {
        modal.remove();
      };
      cancelBtn.addEventListener("click", () => {
        cleanup();
        resolve(false);
      });
      confirmBtn.addEventListener("click", () => {
        cleanup();
        resolve(true);
      });
      modal.addEventListener("click", (e) => {
        if (e.target === modal) {
          cleanup();
          resolve(false);
        }
      });
      const escapeHandler = (e) => {
        if (e.key === "Escape") {
          cleanup();
          resolve(false);
          document.removeEventListener("keydown", escapeHandler);
        }
      };
      document.addEventListener("keydown", escapeHandler);
      document.body.appendChild(modal);
      confirmBtn.focus();
    });
  }
  destroy() {
    var _a;
    (_a = this.timeline) == null ? void 0 : _a.destroy();
    this.timeline = null;
    this.container = null;
  }
}
const app = new TimelineApp();
window.timelineApp = app;
export {
  TimelineApp,
  TimelineApp as default
};
//# sourceMappingURL=timeline.js.map
