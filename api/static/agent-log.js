// 共用的 Agent 執行 Log 渲染工具
// 同時供 chat.html（右側 log 面板）與 graph.html（節點詳細面板）使用

const _BADGE_LABEL = {
  compress: '壓縮', think: '思考', tool: '工具', result: '結果',
  eval: '評估', done: '完成', error: '錯誤'
}

const _STATUS_LABEL = {
  sufficient:       '✅ 資料足夠',
  need_more_search: '🔍 繼續搜尋',
  need_user_input:  '💬 需要補充',
  cannot_answer:    '❌ 無法回答'
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function makeCollapsible(summary, body, color) {
  const copiedText = encodeURIComponent(String(body))
  return `<details class="log-collapsible">
    <summary class="log-collapsible-summary" style="color:${color}">
      <span class="log-collapsible-label">▶ ${escHtml(summary)}</span>
    </summary>
    <div class="log-collapsible-actions">
      <button type="button" class="log-copy-btn" data-log-copy="${copiedText}">複製全文</button>
    </div>
    <pre class="log-collapsible-body">${escHtml(body)}</pre>
  </details>`
}

function _formatArgs(args) {
  if (!args || Object.keys(args).length === 0) return null
  return Object.entries(args)
    .map(([k, v]) => {
      const val = Array.isArray(v) ? v.join(', ') : String(v)
      return `${k}: ${val}`
    })
    .join('\n')
}

async function _copyLogText(text, button) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = text
      textarea.setAttribute('readonly', 'readonly')
      textarea.style.position = 'fixed'
      textarea.style.left = '-9999px'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      textarea.remove()
    }
    if (button) {
      const prev = button.textContent
      button.textContent = '已複製'
      button.disabled = true
      setTimeout(() => {
        button.textContent = prev
        button.disabled = false
      }, 1200)
    }
  } catch (err) {
    if (button) button.textContent = '複製失敗'
  }
}

document.addEventListener('click', (event) => {
  const button = event.target.closest('.log-copy-btn')
  if (!button) return
  const encoded = button.getAttribute('data-log-copy')
  if (!encoded) return
  _copyLogText(decodeURIComponent(encoded), button)
})

// 在指定的 logPanel 容器內加入一筆 log
function addLogEntry(logPanel, type, main, detail = null) {
  const entry = document.createElement('div')
  entry.className = 'log-entry ' + type

  const badge = document.createElement('div')
  badge.className = 'log-badge ' + type
  badge.textContent = _BADGE_LABEL[type] || type
  entry.appendChild(badge)

  const mainEl = document.createElement('div')
  mainEl.className = 'log-main'
  mainEl.textContent = main
  entry.appendChild(mainEl)

  if (detail) {
    const detailEl = document.createElement('div')
    detailEl.className = 'log-detail'
    detailEl.innerHTML = detail   // allow <span class="hl"> for highlights
    entry.appendChild(detailEl)
  }

  logPanel.appendChild(entry)
  logPanel.scrollTop = logPanel.scrollHeight
  return entry
}

function addLogSep(logPanel, label) {
  const sep = document.createElement('div')
  sep.className = 'log-sep'
  sep.textContent = '── ' + label + ' ──'
  logPanel.appendChild(sep)
  logPanel.scrollTop = logPanel.scrollHeight
  return sep
}
