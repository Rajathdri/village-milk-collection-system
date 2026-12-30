(() => {
    "use strict";

    const SVG_NS = "http://www.w3.org/2000/svg";
    const WIDTH = 800;
    const HEIGHT = 320;
    const PLOT = { left: 58, right: 24, top: 24, bottom: 48 };
    let chartId = 0;

    function svgElement(tag, attributes = {}) {
        const element = document.createElementNS(SVG_NS, tag);
        Object.entries(attributes).forEach(([key, value]) => {
            element.setAttribute(key, String(value));
        });
        return element;
    }

    function formatValue(value, unit) {
        const formatted = new Intl.NumberFormat(undefined, {
            maximumFractionDigits: 1
        }).format(value);
        return unit ? `${formatted} ${unit}` : formatted;
    }

    function shortValue(value) {
        if (value >= 1000000) return `${(value / 1000000).toFixed(1)}m`;
        if (value >= 10000) return `${(value / 1000).toFixed(0)}k`;
        if (value >= 1000) return `${(value / 1000).toFixed(1)}k`;
        return Number.isInteger(value) ? String(value) : value.toFixed(1);
    }

    function smoothPath(points) {
        if (!points.length) return "";
        if (points.length === 1) return `M ${points[0].x} ${points[0].y}`;

        let path = `M ${points[0].x} ${points[0].y}`;
        for (let index = 0; index < points.length - 1; index += 1) {
            const current = points[index];
            const next = points[index + 1];
            const middleX = (current.x + next.x) / 2;
            path += ` C ${middleX} ${current.y}, ${middleX} ${next.y}, ${next.x} ${next.y}`;
        }
        return path;
    }

    function csvCell(value) {
        return `"${String(value).replace(/"/g, '""')}"`;
    }

    function initGraph(root) {
        const dataElement = root.querySelector(".graph-data");
        const svg = root.querySelector("[data-graph-svg]");
        const stage = root.querySelector("[data-graph-stage]");
        const tooltip = root.querySelector("[data-graph-tooltip]");
        const legend = root.querySelector("[data-graph-legend]");

        if (!dataElement || !svg || !stage || !tooltip) return;

        let data;
        try {
            data = JSON.parse(dataElement.textContent);
        } catch (error) {
            console.error("Unable to read dashboard graph data.", error);
            root.classList.add("graph-error");
            return;
        }

        const labels = Array.isArray(data.labels) ? data.labels.map(String) : [];
        const dates = Array.isArray(data.dates) ? data.dates.map(String) : [];
        const series = Array.isArray(data.series)
            ? data.series.map((item, index) => ({
                name: String(item.name || `Series ${index + 1}`),
                color: String(item.color || (index ? "#C45EEB" : "#55DDF2")),
                values: Array.isArray(item.values)
                    ? item.values.map(value => Number(value) || 0)
                    : []
            }))
            : [];
        const unit = String(data.unit || "");
        const rangeButtons = Array.from(root.querySelectorAll("[data-chart-range]"));
        const modeButtons = Array.from(root.querySelectorAll("[data-chart-mode]"));
        const initialModeButton = modeButtons.find(button => button.getAttribute("aria-pressed") === "true");
        const initialRangeButton = rangeButtons.find(button => button.getAttribute("aria-pressed") === "true");
        let mode = initialModeButton ? initialModeButton.dataset.chartMode : "line";
        let range = root.dataset.initialRange || (initialRangeButton ? initialRangeButton.dataset.chartRange : "all");
        const instanceId = `dashboard-graph-${++chartId}`;

        root.dataset.chartMode = mode;
        root.dataset.chartRange = range;
        svg.setAttribute("viewBox", `0 0 ${WIDTH} ${HEIGHT}`);
        svg.setAttribute("preserveAspectRatio", "xMidYMid meet");

        function selectedCount() {
            if (range === "today" || range === "1m") return 1;
            if (range === "7d" || range === "3m") return range === "7d" ? 7 : 3;
            if (range === "30d" || range === "6m") return range === "30d" ? 30 : 6;
            return labels.length;
        }

        function selectedData() {
            const count = Math.min(labels.length, selectedCount());
            const start = Math.max(0, labels.length - count);
            return {
                labels: labels.slice(start),
                dates: dates.slice(start),
                start,
                series: series.map(item => ({
                    name: item.name,
                    color: item.color,
                    values: item.values.slice(start, start + count)
                }))
            };
        }

        function showTooltip(index, clientX, clientY) {
            const selected = selectedData();
            if (index < 0 || index >= selected.labels.length) return;

            const title = document.createElement("strong");
            title.className = "graph-tooltip-title";
            title.textContent = selected.labels[index];
            tooltip.replaceChildren(title);

            selected.series.forEach(item => {
                const row = document.createElement("span");
                row.className = "graph-tooltip-row";
                row.style.setProperty("--series-color", item.color);
                row.textContent = `${item.name}: ${formatValue(item.values[index] || 0, unit)}`;
                tooltip.appendChild(row);
            });

            const total = selected.series.reduce((sum, item) => sum + (item.values[index] || 0), 0);
            const totalRow = document.createElement("strong");
            totalRow.className = "graph-tooltip-total";
            totalRow.textContent = `Total: ${formatValue(total, unit)}`;
            tooltip.appendChild(totalRow);

            const stageBounds = stage.getBoundingClientRect();
            const maxLeft = Math.max(8, stageBounds.width - 190);
            const left = Math.min(maxLeft, Math.max(8, clientX - stageBounds.left + 12));
            const top = Math.max(8, clientY - stageBounds.top - 18);
            tooltip.style.left = `${left}px`;
            tooltip.style.top = `${top}px`;
            tooltip.hidden = false;
        }

        function updateMetrics(selected) {
            const totals = selected.labels.map((_, index) =>
                selected.series.reduce((sum, item) => sum + (item.values[index] || 0), 0)
            );
            const total = totals.reduce((sum, value) => sum + value, 0);
            const average = totals.length ? total / totals.length : 0;
            const peakIndex = totals.reduce(
                (best, value, index) => value > (totals[best] || -1) ? index : best,
                0
            );
            const peakDisplay = totals.length
                ? `${selected.labels[peakIndex]} · ${formatValue(totals[peakIndex] || 0, unit)}`
                : "—";

            const totalElement = root.querySelector('[data-chart-metric="total"]');
            const averageElement = root.querySelector('[data-chart-metric="average"]');
            const peakElement = root.querySelector('[data-chart-metric="peak"]');
            if (totalElement) totalElement.textContent = formatValue(total, unit);
            if (averageElement) averageElement.textContent = formatValue(average, unit);
            if (peakElement) peakElement.textContent = peakDisplay;
        }

        function updateLegend(selected) {
            if (!legend) return;
            legend.replaceChildren();
            selected.series.forEach(item => {
                const entry = document.createElement("span");
                entry.className = "graph-legend-item";
                entry.style.setProperty("--series-color", item.color);
                entry.textContent = item.name;
                legend.appendChild(entry);
            });
        }

        function draw() {
            const selected = selectedData();
            const count = selected.labels.length;
            svg.replaceChildren();
            tooltip.hidden = true;
            root.dataset.chartMode = mode;
            root.dataset.chartRange = range;
            updateMetrics(selected);
            updateLegend(selected);

            const plotWidth = WIDTH - PLOT.left - PLOT.right;
            const plotHeight = HEIGHT - PLOT.top - PLOT.bottom;
            const allValues = selected.series.flatMap(item => item.values);
            const maximum = Math.max(1, ...allValues);
            const axisMaximum = Math.ceil(maximum / 4) * 4 || 1;
            const xAt = index => count <= 1
                ? PLOT.left + plotWidth / 2
                : PLOT.left + (plotWidth * index) / (count - 1);
            const yAt = value => PLOT.top + plotHeight - (value / axisMaximum) * plotHeight;
            const baseline = PLOT.top + plotHeight;

            for (let tick = 0; tick <= 4; tick += 1) {
                const value = (axisMaximum * tick) / 4;
                const y = yAt(value);
                svg.appendChild(svgElement("line", {
                    x1: PLOT.left,
                    x2: WIDTH - PLOT.right,
                    y1: y,
                    y2: y,
                    class: "graph-grid-line"
                }));
                const axisLabel = svgElement("text", {
                    x: PLOT.left - 10,
                    y: y + 4,
                    "text-anchor": "end",
                    class: "graph-axis-label"
                });
                axisLabel.textContent = shortValue(value);
                svg.appendChild(axisLabel);
            }

            if (!count || !selected.series.length) {
                const empty = svgElement("text", {
                    x: WIDTH / 2,
                    y: HEIGHT / 2,
                    "text-anchor": "middle",
                    class: "graph-empty-label"
                });
                empty.textContent = "No chart data is available";
                svg.appendChild(empty);
                return;
            }

            if (mode === "bar") {
                const groupWidth = plotWidth / Math.max(count, 1);
                const barWidth = Math.max(3, Math.min(24, groupWidth / (selected.series.length + 1)));
                selected.labels.forEach((label, index) => {
                    const groupStart = PLOT.left + groupWidth * index + groupWidth / 2;
                    selected.series.forEach((item, seriesIndex) => {
                        const value = item.values[index] || 0;
                        const x = groupStart + (seriesIndex - (selected.series.length - 1) / 2) * barWidth - barWidth / 2;
                        const y = yAt(value);
                        const bar = svgElement("rect", {
                            x,
                            y,
                            width: Math.max(2, barWidth - 3),
                            height: Math.max(0, baseline - y),
                            rx: 4,
                            fill: item.color,
                            class: "graph-bar",
                            "data-graph-index": index,
                            tabindex: "0",
                            "aria-label": `${label}, ${item.name}: ${formatValue(value, unit)}`
                        });
                        svg.appendChild(bar);
                    });
                    if (count <= 12 || index === 0 || index === count - 1 || index % 5 === 0) {
                        addAxisLabel(label, xAt(index));
                    }
                });
            } else {
                const gradientDefs = svgElement("defs");
                selected.series.forEach((item, seriesIndex) => {
                    const gradient = svgElement("linearGradient", {
                        id: `${instanceId}-gradient-${seriesIndex}`,
                        x1: "0",
                        x2: "0",
                        y1: "0",
                        y2: "1"
                    });
                    gradient.appendChild(svgElement("stop", {
                        offset: "0%",
                        "stop-color": item.color,
                        "stop-opacity": mode === "flow" ? "0.5" : "0.28"
                    }));
                    gradient.appendChild(svgElement("stop", {
                        offset: "100%",
                        "stop-color": item.color,
                        "stop-opacity": "0.01"
                    }));
                    gradientDefs.appendChild(gradient);
                });
                svg.insertBefore(gradientDefs, svg.firstChild);

                selected.series.forEach((item, seriesIndex) => {
                    const points = item.values.map((value, index) => ({ x: xAt(index), y: yAt(value) }));
                    if (points.length > 1) {
                        const areaPath = `${smoothPath(points)} L ${points[points.length - 1].x} ${baseline} L ${points[0].x} ${baseline} Z`;
                        svg.appendChild(svgElement("path", {
                            d: areaPath,
                            fill: `url(#${instanceId}-gradient-${seriesIndex})`,
                            class: "graph-area"
                        }));
                    }
                    svg.appendChild(svgElement("path", {
                        d: smoothPath(points),
                        fill: "none",
                        stroke: item.color,
                        "stroke-width": mode === "flow" ? 3 : 3.5,
                        "stroke-linecap": "round",
                        "stroke-linejoin": "round",
                        class: "graph-line"
                    }));
                    points.forEach((point, index) => {
                        svg.appendChild(svgElement("circle", {
                            cx: point.x,
                            cy: point.y,
                            r: count > 14 ? 3.5 : 5,
                            fill: item.color,
                            class: "graph-point",
                            "data-graph-index": index,
                            "data-graph-series": seriesIndex,
                            tabindex: "0",
                            "aria-label": `${selected.labels[index]}, ${item.name}: ${formatValue(item.values[index] || 0, unit)}`
                        }));
                    });
                });

                selected.labels.forEach((label, index) => {
                    if (count <= 12 || index === 0 || index === count - 1 || index % 5 === 0) {
                        addAxisLabel(label, xAt(index));
                    }
                });
            }

            function addAxisLabel(label, x) {
                const text = svgElement("text", {
                    x,
                    y: HEIGHT - 15,
                    "text-anchor": "middle",
                    class: "graph-axis-label graph-axis-category"
                });
                text.textContent = label;
                svg.appendChild(text);
            }
        }

        function exportCsv() {
            const selected = selectedData();
            const rows = [
                ["Date", ...selected.series.map(item => `${item.name} (${unit})`), `Total (${unit})`]
            ];
            selected.labels.forEach((label, index) => {
                const values = selected.series.map(item => item.values[index] || 0);
                rows.push([
                    selected.dates[index] || label,
                    ...values,
                    values.reduce((sum, value) => sum + value, 0)
                ]);
            });
            const csv = rows.map(row => row.map(csvCell).join(",")).join("\r\n");
            const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" });
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = `${root.dataset.exportName || "dairy-dashboard-chart"}-${range}.csv`;
            link.click();
            URL.revokeObjectURL(url);
        }

        modeButtons.forEach(button => {
            button.addEventListener("click", () => {
                mode = button.dataset.chartMode;
                modeButtons.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
                draw();
            });
        });

        rangeButtons.forEach(button => {
            button.addEventListener("click", () => {
                range = button.dataset.chartRange;
                rangeButtons.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
                draw();
            });
        });

        const exportButton = root.querySelector("[data-chart-export]");
        if (exportButton) exportButton.addEventListener("click", exportCsv);

        stage.addEventListener("pointermove", event => {
            const bounds = stage.getBoundingClientRect();
            const selected = selectedData();
            const plotWidth = bounds.width * (WIDTH - PLOT.left - PLOT.right) / WIDTH;
            const localX = event.clientX - bounds.left - bounds.width * PLOT.left / WIDTH;
            const index = selected.labels.length <= 1
                ? 0
                : Math.max(0, Math.min(
                    selected.labels.length - 1,
                    Math.round((localX / plotWidth) * (selected.labels.length - 1))
                ));
            showTooltip(index, event.clientX, event.clientY);

            if (mode === "flow" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
                const relativeX = (event.clientX - bounds.left) / Math.max(bounds.width, 1) - 0.5;
                const relativeY = (event.clientY - bounds.top) / Math.max(bounds.height, 1) - 0.5;
                stage.style.setProperty("--flow-rotate-x", `${(-relativeY * 5).toFixed(2)}deg`);
                stage.style.setProperty("--flow-rotate-y", `${(relativeX * 7).toFixed(2)}deg`);
            }
        });

        stage.addEventListener("pointerleave", () => {
            tooltip.hidden = true;
            stage.style.setProperty("--flow-rotate-x", "0deg");
            stage.style.setProperty("--flow-rotate-y", "0deg");
        });

        stage.addEventListener("focusin", event => {
            const point = event.target.closest("[data-graph-index]");
            if (!point) return;
            const bounds = stage.getBoundingClientRect();
            const x = Number(point.getAttribute("cx") || point.getAttribute("x")) / WIDTH * bounds.width + bounds.left;
            showTooltip(Number(point.dataset.graphIndex), x, bounds.top + 40);
        });

        window.addEventListener("resize", draw, { passive: true });
        draw();
    }

    document.querySelectorAll("[data-graph-lab]").forEach(initGraph);
})();
