# Security

Please report vulnerabilities to **kontakt@applire.de**, not in a public issue. Say what happens, how to reproduce it and what it could lead to. You get an answer within 48 hours, and we aim for a fix within 14 days if it is critical. Fixes go into the latest release only.

## What protects a CV here

**Who can reach it.** Without a password Applire answers only on the computer it runs on: it refuses to listen on any other address, and refuses requests that arrive under a foreign host name (DNS rebinding). With `APPLIRE_PASSWORD` it can be a server. Then everyone who knows the password sees every profile on it: it is meant for a person, a couple or a small counselling office, not for strangers. Put HTTPS in front of it.

**What an agent can do.** An agent gets its own key, for one profile, made and revoked under Profile. Only a fingerprint of the key is stored. With it an agent can read that person's career, applications and documents (not their phone number, street or date of birth, except inside a finished file), add jobs, and have documents written and changed. It cannot confirm facts, delete anything, see other people or reach the settings. It can cause costs with your model provider, up to 40 paid requests a day. What the agent's own provider does with what it reads is between you and them.

**What other websites can do.** Nothing: state-changing requests from other origins are refused, the session cookie is `HttpOnly` and `SameSite`, and the content security policy allows no foreign scripts, fonts or images.

**What leaves the computer.** The text of your files, your answers and the job ad go to the model provider you chose, and nowhere else. With Ollama they stay on your computer. When you paste a link, Applire fetches that page. For the colours of your documents it also fetches the website of the company, unless a recruiter placed the ad. Both see your IP address. No telemetry. If you allow it, Applire asks GitHub once a day for the newest release, and right away when you change that setting. The request says nothing about you or your installation, but GitHub sees the IP address it comes from.

**What is stored.** One SQLite file in the data folder, and your API key in it, both readable for your user account. They are not encrypted, so use disk encryption as for any other private file. A journal of the last 500 steps (what was asked, what the model answered, what failed) is in there too. Deleting a profile deletes its files, applications, documents and journal. `applire report` in a terminal writes journal and documents into a file for finding a fault, without your name, contact details and keys. It stays on your computer: Applire never sends it. "Feedback" in the menu opens your own mail program with the version, your system and the model filled in, and nothing about you.

**Links to job ads.** Only public addresses on the usual ports are fetched, and every redirect is checked again. The name is looked up once for the check and once for the request, so someone who controls a domain could in theory answer differently the second time. The page would be shown to you, not to them.

**Instructions hidden in a job ad.** An ad is a stranger's text. It is marked as such in every prompt, but no marking prevents a model from being talked into odd prose. What limits the damage: the model has no tools, no network and no access to other profiles, its replies are parsed into fixed shapes, and claims it cannot back with your own words do not reach the paper.
