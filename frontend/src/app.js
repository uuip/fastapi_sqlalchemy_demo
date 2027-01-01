const byId = id => document.getElementById(id);
let page = 1;
async function checkApi() {
  try {
    const response = await fetch('/api/health');
    const healthy = response.ok && (await response.json()).ok;
    byId('api').textContent = healthy ? 'API 在线' : 'API 异常';
  } catch {
    byId('api').textContent = 'API 连接失败';
  }
}

async function load(target) {
  const buttons = document.querySelectorAll('button');
  buttons.forEach(b => b.disabled = true);
  byId('status').textContent = '正在读取…';
  try {
    const response = await fetch('/api/books?size=10&page=' + target);
    if (!response.ok) throw new Error(response.status);
    const {data} = await response.json();
    if (data.length || target === 1) {
      page = target;
      byId('books').replaceChildren(...data.map(book => {
        const row = document.createElement('li');
        for (const [tag, value] of [['span',book.book_no],['strong',book.title],['span',book.pages + ' 页']]) {
          const cell = document.createElement(tag);
          cell.textContent = value;
          row.append(cell);
        }
        return row;
      }));
    }
    byId('status').textContent = data.length ? '第 ' + page + ' 页' : target === 1 ? '暂无图书' : '已到末页';
    byId('next').disabled = data.length < 10;
  } catch {
    byId('status').textContent = '读取失败，请刷新重试';
  } finally {
    byId('refresh').disabled = false;
    byId('prev').disabled = page === 1;
  }
}
byId('prev').onclick = () => load(page - 1);
byId('next').onclick = () => load(page + 1);
byId('refresh').onclick = () => { checkApi(); load(page); };
checkApi();
load(page);
