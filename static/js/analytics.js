"use strict";

// The server-rendered table is the source of labels and rounded chart values.
if (window.Chart) {
    for (const section of document.querySelectorAll(".breakdown")) {
        const rows = Array.from(section.querySelectorAll("tbody tr"));
        const values = rows.map(row => row.querySelector("[data-total]")?.dataset.total ?? null);
        if (values.every(value => value === null)) continue;

        const plot = section.querySelector(".report-plot");
        plot.hidden = false;
        new Chart(plot.querySelector("canvas"), {
            type: "bar",
            data: {
                labels: rows.map(row => row.querySelector("th").textContent),
                datasets: [{
                    label: section.querySelector("thead th:last-child").textContent,
                    data: values,
                    backgroundColor: getComputedStyle(section).getPropertyValue("--accent").trim(),
                    maxBarThickness: 38,
                    borderRadius: 5,
                }],
            },
            options: {
                maintainAspectRatio: false,
                animation: false,
                locale: document.documentElement.lang,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: item => rows[item.dataIndex].querySelector("td:last-child strong").textContent,
                        },
                    },
                },
                scales: {
                    x: { grid: { display: false }, ticks: { maxRotation: 0, maxTicksLimit: 5,
                        callback(index) {
                            const label = this.getLabelForValue(index);
                            return label.length > 12 ? label.slice(0, 11) + "…" : label;
                        },
                    } },
                    y: { beginAtZero: true, ticks: { maxTicksLimit: 5 } },
                },
            },
        });
    }
}
