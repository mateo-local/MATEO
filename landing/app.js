const form = document.getElementById('demoForm');
const input = document.getElementById('demoInput');
const messages = document.getElementById('demoMessages');
const replies = [
  'Puedo ayudarte a convertir esa idea en un plan claro, una interfaz o código funcional.',
  'Perfecto. Empecemos por definir el objetivo, las funciones y el primer paso.',
  'Lo tengo. Voy a mantenerlo simple, útil y completamente local.'
];
let replyIndex = 0;
form.addEventListener('submit', event => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  const user = document.createElement('div');
  user.className = 'demo-message user';
  user.innerHTML = `<p>${escapeHtml(text)}</p>`;
  messages.appendChild(user);
  input.value = '';
  setTimeout(() => {
    const assistant = document.createElement('div');
    assistant.className = 'demo-message assistant';
    assistant.innerHTML = `<span class="mini-mark">M</span><div><small>MATEO</small><p>${replies[replyIndex % replies.length]}</p></div>`;
    messages.appendChild(assistant);
    messages.scrollTop = messages.scrollHeight;
    replyIndex++;
  }, 420);
});
function escapeHtml(value) { return value.replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[char])); }
