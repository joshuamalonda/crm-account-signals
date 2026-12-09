"""Step 5: post an alert to Slack through an incoming webhook."""

from alerts.http_client import send_request


def send_slack_alert(webhook_url, message_text):
    send_request("POST", webhook_url, json_body={"text": message_text})
