# The tools for `minion run --local` on this repository. Build it from a trusted checkout:
#   docker build -f docker/verify.Dockerfile -t open-minion-verify .
FROM python:3.12-slim
COPY pyproject.toml /tmp/pyproject.toml
RUN python -c "import tomllib; p = tomllib.load(open('/tmp/pyproject.toml', 'rb')); \
print('\n'.join(p['project']['dependencies'] + p['dependency-groups']['dev']))" > /tmp/requirements.txt \
 && pip install --no-cache-dir -r /tmp/requirements.txt
ENV PYTHONPATH=/work
