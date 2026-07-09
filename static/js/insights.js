// Инициализация графиков на /insights.
// FREQ_ORDERED и FREQ_CATEGORIES — списки [{name, count}, ...], которые
// Flask передаёт из business-rules.get_frequently_ordered() /
// get_frequently_categories() через render_template() + |tojson.

const PALETTE = {
  forest: '#24402a',
  sprout: '#8fbf3f',
  tomato: '#e2503a',
  soft: '#566152',
};

Chart.defaults.font.family = "'Inter', system-ui, sans-serif";
Chart.defaults.color = PALETTE.soft;

function barChart(canvasId, items, color) {
  const ctx = document.getElementById(canvasId);
  if (!ctx || !items || !items.length) return;

  new Chart(ctx, {
    type: 'bar',
    data: {
      labels: items.map(it => it.name),
      datasets: [{
        label: 'Заказов',
        data: items.map(it => it.count),
        backgroundColor: color,
        borderRadius: 5,
        maxBarThickness: 42,
      }]
    },
    options: {
      indexAxis: 'y',
      plugins: { legend: { display: false } },
      scales: {
        x: { beginAtZero: true, grid: { color: '#e6dcc4' } },
        y: { grid: { display: false } }
      }
    }
  });
}

document.addEventListener('DOMContentLoaded', () => {
  if (typeof FREQ_ORDERED !== 'undefined') {
    barChart('orderedChart', FREQ_ORDERED, PALETTE.forest);
  }
  if (typeof FREQ_CATEGORIES !== 'undefined') {
    barChart('categoriesChart', FREQ_CATEGORIES, PALETTE.tomato);
  }
});
