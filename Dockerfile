FROM python:3.12-slim
RUN pip install --no-cache-dir odoo-sizer
# Mount logs at /data, for example:
#   docker run --rm -v /var/log/nginx:/data:ro odoo-sizer logplan /data/access.log
ENTRYPOINT ["odoo-sizer"]
