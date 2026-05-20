// ab_platform.js - Этот скрипт работает на стороне клиента, но подгружается с вашего сервера
(function () {
    // Определяем адрес сервера динамически или жестко
    const scriptEl = document.currentScript;
    let SERVER_URL = "http://127.0.0.1:8000"; // дефолт для локалки

    if (scriptEl && scriptEl.src) {
        const urlObj = new URL(scriptEl.src);
        SERVER_URL = urlObj.origin; // Получим "https://api.yourdomain.com"
    }

    const userId = localStorage.getItem('ab_user_id') || 'u_' + Math.random().toString(36).substr(2, 9);
    localStorage.setItem('ab_user_id', userId);

    // Генерируем или берем существующий ID пользователя
    //const userId = localStorage.getItem('ab_user_id') || 'u_' + Math.random().toString(36).substr(2, 9);
    //localStorage.setItem('ab_user_id', userId);

    async function initAB() {
        try {
            const currentUrl = window.location.href;
            // Запрос к вашему FastAPI за конфигурацией
            const res = await fetch(`${SERVER_URL}/client_config?url=${encodeURIComponent(currentUrl)}&user_id=${userId}`);
            if (!res.ok) return;
            const data = await res.json();

            if (!data.active_experiments || data.active_experiments.length === 0) return;

            data.active_experiments.forEach(exp => {
                const variant = exp.variant;

                // 1. Если выпал вариант B — подменяем элементы
                if (variant === 'B' && exp.changes) {
                    exp.changes.forEach(change => {
                        document.querySelectorAll(change.selector).forEach(el => {
                            if (change.change_type === 'text' || !change.change_type) {
                                el.innerText = change.value_b;
                            } else if (change.change_type === 'style') {
                                el.style.cssText = change.value_b;
                            }
                        });
                    });
                }

                // 2. Навешиваем трекинг кликов для аналитики
                if (exp.changes) {
                    exp.changes.forEach(change => {
                        document.querySelectorAll(change.selector).forEach(el => {
                            if (!el.dataset.abTracked) {
                                el.addEventListener('click', function () {
                                    fetch(`${SERVER_URL}/log_event`, {
                                        method: 'POST',
                                        headers: { 'Content-Type': 'application/json' },
                                        body: JSON.stringify({
                                            user_id: userId,
                                            experiment_name: exp.name,
                                            variation: variant,
                                            event_type: "click"
                                        })
                                    }).catch(err => console.error(err));
                                });
                                el.dataset.abTracked = "true";
                            }
                        });
                    });
                }

                // 3. Отправляем событие просмотра страницы (View)
                fetch(`${SERVER_URL}/log_event`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        user_id: userId,
                        experiment_name: exp.name,
                        variation: variant,
                        event_type: "view"
                    })
                }).catch(err => console.error(err));
            });
        } catch (e) {
            console.error("A/B Platform error:", e);
        }
    }

    // Слушатель для режима предпросмотра (Live Preview в iframe админки)
    window.addEventListener('message', function (event) {
        if (event.data.type === 'preview_update') {
            const { selector, text, style } = event.data;
            document.querySelectorAll(selector).forEach(el => {
                if (text !== undefined) el.innerText = text;
                if (style !== undefined) el.style.cssText = style;
            });
        }
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initAB);
    } else {
        initAB();
    }
})();