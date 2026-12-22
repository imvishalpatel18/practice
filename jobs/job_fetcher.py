import json
import os
import re
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.request import Request, urlopen

# Add or remove company slugs from their public ATS career URLs
COMPANIES = {
    "greenhouse": [
        "stripe", "databricks", "gitlab", "cloudflare", "twilio",
        "elastic", "mongodb", "coinbase", "razorpay", "postman",
        "browserstack", "rubrik", "nutanix", "confluent", "zscaler"
    ],
    "lever": [
        "atlassian", "plaid", "palantir", "kavak", "tekion"
    ],
    "ashby": [
        "deel", "linear", "ramp", "retool", "vanta", "atlan"
    ]
}

ROLE_KEYWORDS = [
    "principal", "staff", "lead", "architect", "engineering manager", "tech lead"
]
TECH_KEYWORDS = [
    "java", "spring", "microservices", "backend", "distributed", "aws", "kubernetes","spring boot", "j2ee", "java17", "docker", "datadog"
]
INDIA_KEYWORDS = [
    "india", "apac", "bengaluru", "bangalore", "chennai", "hyderabad",
    "pune", "mumbai", "delhi", "gurgaon", "noida", "anywhere"
]
REMOTE_KEYWORDS = ["remote", "work from home", "wfh", "distributed", "anywhere"]

SEEN_FILE = "seen_jobs.json"


def fetch_json(url: str):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (JobAlertBot/1.0)"})
    try:
        with urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"Skipping {url}: {e}")
        return None


def strip_html(raw_html: str) -> str:
    return re.sub(r"<[^<]+?>", " ", raw_html or "").lower()


def is_relevant(title: str, location: str, description: str) -> bool:
    t = title.lower()
    loc = location.lower()
    desc = strip_html(description)
    combined = f"{t} {loc} {desc}"

    has_role = any(k in t for k in ROLE_KEYWORDS)
    has_tech = any(k in t or k in desc[:2500] for k in TECH_KEYWORDS)
    has_remote = any(k in loc or k in t for k in REMOTE_KEYWORDS)
    has_india = any(k in loc for k in INDIA_KEYWORDS) or (
        "remote" in loc and "india" in desc[:1500]
    )

    # Exclude explicitly US/EU-only remote tags
    us_only = any(
        bad in loc
        for bad in ["us only", "usa only", "united states only", "north america only", "emea only"]
    )

    return has_role and has_tech and has_remote and has_india and not us_only


def scan_greenhouse(slug: str) -> list[dict]:
    data = fetch_json(f"https://greenhouse.io{slug}/jobs?content=true")
    if not data:
        return []
    matches = []
    for job in data.get("jobs", []):
        title = job.get("title", "")
        location = (job.get("location") or {}).get("name", "")
        content = job.get("content", "")
        if is_relevant(title, location, content):
            matches.append({
                "id": f"gh-{slug}-{job['id']}",
                "company": slug.capitalize(),
                "title": title,
                "location": location,
                "url": job.get("absolute_url", "")
            })
    return matches


def scan_lever(slug: str) -> list[dict]:
    data = fetch_json(f"https://lever.co{slug}?mode=json")
    if not isinstance(data, list):
        return []
    matches = []
    for job in data:
        title = job.get("text", "")
        location = (job.get("categories") or {}).get("location", "")
        content = job.get("descriptionPlain", "")
        if is_relevant(title, location, content):
            matches.append({
                "id": f"lv-{slug}-{job['id']}",
                "company": slug.capitalize(),
                "title": title,
                "location": location,
                "url": job.get("hostedUrl", "")
            })
    return matches


def scan_ashby(slug: str) -> list[dict]:
    data = fetch_json(f"https://ashbyhq.com{slug}")
    if not data:
        return []
    matches = []
    for job in data.get("jobs", []):
        title = job.get("title", "")
        location = job.get("location", "")
        if job.get("isRemote"):
            location = f"Remote - {location}"
        content = job.get("descriptionPlain", "")
        if is_relevant(title, location, content):
            matches.append({
                "id": f"ab-{slug}-{job['id']}",
                "company": slug.capitalize(),
                "title": title,
                "location": location,
                "url": job.get("jobUrl", "")
            })
    return matches


def send_email(new_jobs: list[dict]):
    sender = os.environ["GMAIL_USER"]
    app_password = os.environ["GMAIL_APP_PASSWORD"]
    recipient = os.environ.get("RECIPIENT_EMAIL", sender)

    today = datetime.now().strftime("%d %b %Y")
    subject = f"Daily Remote Java Lead/Principal Digest ({len(new_jobs)} new) - {today}"

    rows = "".join(
        f"""
        <tr>
          <td style="padding:10px;border-bottom:1px solid #e5e7eb;"><b>{j['company']}</b></td>
          <td style="padding:10px;border-bottom:1px solid #e5e7eb;">
            <a href="{j['url']}" style="color:#1d4ed8;text-decoration:none;font-weight:600;">{j['title']}</a>
          </td>
          <td style="padding:10px;border-bottom:1px solid #e5e7eb;color:#4b5563;">{j['location']}</td>
        </tr>
        """
        for j in new_jobs
    )

    html = f"""
    <html>
      <body style="font-family:Arial,sans-serif;color:#111827;">
        <h3>New India-Remote Principal / Lead Java & Cloud Roles ({today})</h3>
        <table style="border-collapse:collapse;width:100%;max-width:800px;">
          <thead>
            <tr style="background:#f3f4f6;text-align:left;">
              <th style="padding:10px;">Company</th>
              <th style="padding:10px;">Role</th>
              <th style="padding:10px;">Location</th>
            </tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP_SSL("https://gmail.com", 465) as server:
        server.login(sender, app_password)
        server.sendmail(sender, [recipient], msg.as_string())


def main():
    seen = set(json.load(open(SEEN_FILE))) if os.path.exists(SEEN_FILE) else set()
    discovered = []

    for slug in COMPANIES["greenhouse"]:
        discovered.extend(scan_greenhouse(slug))
    for slug in COMPANIES["lever"]:
        discovered.extend(scan_lever(slug))
    for slug in COMPANIES["ashby"]:
        discovered.extend(scan_ashby(slug))

    new_jobs = [j for j in discovered if j["id"] not in seen]
    print(f"Total matched: {len(discovered)} | New today: {len(new_jobs)}")

    if new_jobs:
        send_email(new_jobs)
        for j in new_jobs:
            seen.add(j["id"])
        with open(SEEN_FILE, "w") as f:
            json.dump(sorted(seen), f, indent=2)


if __name__ == "__main__":
    main()
