const PALETTE = {
  forest: '#24402a',
  sprout: '#8fbf3f',
  tomato: '#e2503a',
  ink: '#1e2a1e',
  soft: '#566152',
};

Chart.defaults.font.family = "'Inter', system-ui, sans-serif";
Chart.defaults.color = PALETTE.soft;

function initCategoriesChart() {
  const ctx = document.getElementById('categoriesChart');
  if (!ctx || typeof CATEGORIES_CHART === 'undefined') return;

  new Chart(ctx, {
    type: 'bar',
    data: {
      labels: CATEGORIES_CHART.labels,
      datasets: [{
        label: 'Заказов из категории',
        data: CATEGORIES_CHART.data,
        backgroundColor: PALETTE.forest,
        borderRadius: 6,
        maxBarThickness: 60,
      }]
    },
    options: {
      indexAxis: 'y',
      plugins: { 
        legend: { display: false },
        title: {
          display: true,
          text: 'Топ-10 категорий по количеству заказов',
          font: { size: 16, weight: 'bold' },
          color: PALETTE.ink
        }
      },
      scales: {
        x: { 
          beginAtZero: true, 
          grid: { color: '#e6dcc4' },
          title: {
            display: true,
            text: 'Количество заказов',
            color: PALETTE.soft
          }
        },
        y: { 
          grid: { display: false }
        }
      }
    }
  });
}

document.addEventListener('DOMContentLoaded', () => {
  initCategoriesChart();
});