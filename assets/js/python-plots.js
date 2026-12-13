// Render figures on the page while the pupil's program runs in its Worker.
(() => {
  const container = document.getElementById('pythonPlots');
  const charts = [];
  function clear() {
    for (const chart of charts) chart.destroy();
    charts.length = 0;
    container.replaceChildren();
  }
  function show({series, labels, limits}) {
    const figure = document.createElement('figure');
    figure.style.cssText = 'position:relative;width:100%;height:clamp(220px,38vh,420px);margin:0';
    const canvas = document.createElement('canvas');
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', [labels.title || 'Figure', labels.x, labels.y].filter(Boolean).join(' · '));
    figure.append(canvas);
    container.append(figure);
    const scales = {};
    for (const axis of ['x', 'y']) {
      const bounds = limits[axis];
      scales[axis] = {type:'linear', title:{display:!!labels[axis], text:labels[axis]}};
      if (bounds) Object.assign(scales[axis], {min:Math.min(...bounds), max:Math.max(...bounds), reverse:bounds[0] > bounds[1]});
    }
    const datasets = series.map(item => ({
      type: item.type, data: item.points, label: item.label || '',
      backgroundColor: item.color || '#4285c6', borderColor: item.color || '#4285c6',
      pointRadius: 0, borderWidth: item.type === 'line' ? 2 : 0
    }));
    charts.push(new Chart(canvas, {type:'line', data:{datasets}, options:{
      scales, responsive:true, maintainAspectRatio:false, animation:false,
      plugins:{legend:{display:series.some(item => item.label)}, title:{display:!!labels.title, text:labels.title}}
    }}));
  }
  window.pythonPlots = {clear, show};
})();
