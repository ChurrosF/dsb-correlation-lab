# Imagem opcional para rodar a UI fora do cluster.
# O caminho principal e o ConfigMap gerado pelo kustomization; este Dockerfile
# existe para desenvolvimento local e para publicar a UI em outro ambiente.
FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html styles.css app.js cytoscape.min.js /usr/share/nginx/html/

EXPOSE 8080
