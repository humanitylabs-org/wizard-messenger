FROM python:3.12-slim
RUN pip install --no-cache-dir -q aiohttp==3.10.10
COPY fake_slack.py /fake_slack.py
CMD ["python", "/fake_slack.py"]
