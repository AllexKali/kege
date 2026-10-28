# Общий серверный кэш для статики фронтенда.
#
# Nitro отдаёт заранее сжатые .br/.gz в зависимости от Accept-Encoding.
# Ключ кэша обязан учитывать этот заголовок: иначе brotli-ответ мог бы
# достаться клиенту, который его не поддерживает.
proxy_cache kege_static;
proxy_cache_key "$scheme$request_method$host$request_uri|$http_accept_encoding";
proxy_cache_valid 200 7d;
proxy_cache_valid 301 302 1h;
proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;
proxy_cache_background_update on;
proxy_cache_lock on;
proxy_cache_lock_timeout 5s;
proxy_cache_revalidate on;
add_header X-Cache-Status $upstream_cache_status always;
