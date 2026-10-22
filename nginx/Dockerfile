# # nginx для продакшн-стека KEGE: HTTPS-реверс-прокси перед frontend и backend.
# #
# # Базовый alpine-образ nginx не содержит CLI openssl, а он нужен для
# # автоматической генерации самоподписанного сертификата при первом запуске.
# FROM nginx:1.27-alpine


# # RUN sed -i 's/dl-cdn.alpinelinux.org/mirror.yandex.ru/g' /etc/apk/repositories

# # RUN apk add --no-cache openssl

# # Скрипты из /docker-entrypoint.d выполняются автоматически при старте контейнера.
# # Наш скрипт генерирует самоподписанный сертификат, если настоящий ещё не подложен.
# # chmod +x обязателен: nginx запускает только исполняемые .sh (иначе игнорирует).
# COPY docker-entrypoint.d/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
# RUN chmod +x /docker-entrypoint.d/10-self-signed-cert.sh


FROM nginx:1.27-alpine

# Устанавливаем openssl локально без скачиванияINDEX-файлов из интернета
RUN apk add --no-cache openssl

# Копируем конфигурационные файлы nginx
COPY nginx.conf /etc/nginx/nginx.conf
COPY conf.d/ /etc/nginx/conf.d/

# Копируем скрипты инициализации
COPY docker-entrypoint.d/ /docker-entrypoint.d/
RUN chmod +x /docker-entrypoint.d/*
