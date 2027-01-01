FROM nginx:1.31-alpine
COPY nginx.conf.template /etc/nginx/nginx.conf.template
COPY --link src/ /usr/share/nginx/html/
ENV BACKEND_UPSTREAM=http://backend:80
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["sh", "-ec", "envsubst '$BACKEND_UPSTREAM' < /etc/nginx/nginx.conf.template > /tmp/nginx.conf && exec nginx -c /tmp/nginx.conf -g 'daemon off;'"]
