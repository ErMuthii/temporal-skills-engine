# Skill kinds and the expanded v5 vocabulary

Status: **promoted and extracted** as `local-skills/v5-reviewed-2892fb67927d` (batch
`5d10aaafc41e…`, all 109,814 postings). The previous v4 batch is kept for comparison.

Every term has a `kind` (what a learner would study) alongside its domain `category`. Terms come
from five sources: 164 carried over from v3, 77 added by hand in the v5 base
(certifications, methodologies, concepts and tools), 54 O*NET terms approved in October,
129 from the open-vocabulary expansion below, and 2 corrected by the project owner after it.

## How the vocabulary was expanded

1. **Harvest** (`make vocab-harvest`): the pinned local GLiNER model read 5,000 postings, spread
   across role families and months. It used extra labels so that certifications, methodologies
   and concepts surface too. The untouched test sample and the development sample were excluded
   by key and text hash.
2. **Discover** (`make vocab-discover`): untracked spans were grouped by spelling. Degree,
   requirement and job-title wording was dropped, and so were ordinary English words unless GLiNER
   called them a product. Each group was then counted across the whole corpus. 6,601 groups
   appear in 20 or more postings.
3. **Rank by model evidence:** case-blind counting inflates ordinary words ("Teams", "Make"). So
   candidates are ordered by how often GLiNER flagged them where they appear, keeping a rate of
   at least 0.2 (5,043 candidates), best-evidenced first.
4. **Groq triage** (`make vocab-triage SEND=1`): `openai/gpt-oss-120b` saw each name, its
   spellings, its posting count, two excerpts and the closest existing terms. It decided between
   a new term, an alias or a rejection, with a kind and a domain. The free tier covers about 250
   candidates per day; re-running resumes where it stopped.
5. **Record** (`make vocab-record WRITE=1`): decisions are stored automatically as provisional,
   under the reviewer `groq-auto:<model>`. Additions and merges need high confidence (medium is
   accepted for named products). Spellings that are ordinary words only match in exact case and
   are never merged as aliases. Anything else waits for a person.
6. **Promote** (`make candidate-promote EXTRA_DISCOVERY_ROOTS=…`) builds an immutable snapshot
   from the base plus every recorded decision.

## Results so far (first 252 candidates triaged)

| Vocabulary | Terms | LLM-marked mentions caught (held-out silver half, 2,410 mentions) |
|---|---|---|
| v4 | 218 | 46.3% |
| v5 base | 241 | 47.2% |
| local-skills/v5-reviewed-2892fb67927d | 426 | 60.4% |

Monthly share of postings with **no** tracked skill fell from 10.2–11.0% (v4) to 6.6–7.6% (v5).
The coverage measure compares exact surfaces against Groq silver labels, which are themselves
unverified. Precision has not been measured; the blind 200-posting test set is still the place
to measure it.

## Corrections by the project owner

Four Groq decisions were reviewed and replaced by later decisions (the latest decision for a
candidate wins; the originals stay in the audit trail):
- "data architecture" is **rejected** rather than merged into *Software architecture*.
- "CISA" is **rejected** rather than merged into *Certified Information Systems Auditor*, because
  in US postings it often names the government agency.
- "MCP" is **approved** as the concept *Model Context Protocol*, matched only as "MCP" in capitals.
- "ISO 13485" is a **concept** (a medical-device quality standard), not a certification.

## Classification rules

| Kind | Rule | Examples |
|---|---|---|
| Tool / platform | Software or a service you install, operate or sign in to | Docker, PostgreSQL, AWS, Nmap |
| Language | Programming, query, scripting, markup or hardware-description languages | Python, SQL, Bash |
| Framework / library | Code you import or build on inside your own program | React, pandas, pytest |
| Skill area | A capability or activity rather than a product | Data analysis, penetration testing |
| Concept / principle | Ideas, architectures, protocols and standards | OOP, microservices, TCP/IP |
| Methodology | A way of organising work or delivery | Agile, Scrum, CI/CD, ITIL |
| Certification | An awarded credential | CCNA, AWS Certified Solutions Architect |



## Tools & platforms (175)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| Active Directory | Cloud and systems | Microsoft Active Directory | v3 |
| Adobe Analytics | O*NET model-assisted provisional | — | O*NET |
| AKS | Cloud and systems | — | Groq (auto, provisional) |
| Amazon Athena | Cloud and systems | Athena | Groq (auto, provisional) |
| Amazon CloudWatch | Cloud and systems | CloudWatch | Groq (auto, provisional) |
| Amazon DynamoDB | Databases | DynamoDB | v3 |
| Amazon EC2 | Cloud and systems | EC2 | Groq (auto, provisional) |
| Amazon ECS | Cloud and systems | ECS | Groq (auto, provisional) |
| Amazon EKS | Cloud and systems | EKS | Groq (auto, provisional) |
| Amazon Redshift | Databases | Redshift | v3 |
| Amazon S3 (exact case) | Cloud and systems | S3 | Groq (auto, provisional) |
| Amazon SQS | Cloud and systems | SQS | Groq (auto, provisional) |
| Android SDK | Development tools and methods | — | Groq (auto, provisional) |
| Ansible | Cloud and systems | — | v3 |
| Antivirus | Networks and security | — | v3 |
| Apache Airflow | Data and AI | Airflow | v3 |
| Apache Cassandra | Databases | Cassandra | v3 |
| Apache Hadoop | Data and AI | Hadoop | v3 |
| Apache HTTP Server | Cloud and systems | Apache web server | v3 |
| Apache Kafka | O*NET model-assisted provisional | Kafka | O*NET |
| Apache Spark | Data and AI | Spark | v3 |
| Apache Tomcat | O*NET model-assisted provisional | — | O*NET |
| API Gateway | Cloud and systems | API gateways | Groq (auto, provisional) |
| ArgoCD | Delivery and testing | — | Groq (auto, provisional) |
| AWS | Cloud and systems | Amazon Web Services | v3 |
| AWS Bedrock (exact case) | Cloud and systems | Bedrock | Groq (auto, provisional) |
| AWS CDK | Cloud and systems | CDK | Groq (auto, provisional) |
| AWS CloudFormation | Cloud and systems | CloudFormation | Groq (auto, provisional) |
| AWS Glue (exact case) | Cloud and systems | Glue | Groq (auto, provisional) |
| AWS Lambda (exact case) | Cloud and systems | Lambda, Lambdas | Groq (auto, provisional) |
| AWS Step Functions | Cloud and systems | Step Functions | Groq (auto, provisional) |
| Azure | Cloud and systems | Microsoft Azure | v3 |
| Azure DevOps | Cloud and systems | — | Groq (auto, provisional) |
| Azure HDInsight | Data and AI | HDInsight, HD Insight | v3 |
| BigQuery | O*NET model-assisted provisional | — | O*NET |
| Bitbucket | Delivery and testing | — | v5 base (new) |
| Burp Suite | Networks and security | — | v5 base (new) |
| Ceph | Cloud and systems | — | v3 |
| ChatGPT | Data and AI | — | Groq (auto, provisional) |
| Chef (exact case) | Delivery and testing | — | Groq (auto, provisional) |
| Cisco IOS | O*NET model-assisted provisional | — | O*NET |
| Claude | Data and AI | — | Groq (auto, provisional) |
| Claude Code | Development tools and methods | — | Groq (auto, provisional) |
| ClickHouse | Databases | — | Groq (auto, provisional) |
| CMake | O*NET model-assisted provisional | — | O*NET |
| Codex (exact case) | Data and AI | — | Groq (auto, provisional) |
| Confluence | Development tools and methods | — | v3 |
| CrewAI | Data and AI | — | Groq (auto, provisional) |
| CrowdStrike | Networks and security | — | Groq (auto, provisional) |
| Cucumber (exact case) | Delivery and testing | — | Groq (auto, provisional) |
| Cursor (exact case) | Development tools and methods | — | Groq (auto, provisional) |
| CyberArk | O*NET model-assisted provisional | — | O*NET |
| Database activity monitoring | Networks and security | DAM | v3 |
| Databricks | Data and AI | — | v5 base (new) |
| Datadog (exact case) | Cloud and systems | — | Groq (auto, provisional) |
| dbt | Data and AI | — | Groq (auto, provisional) |
| Docker | Cloud and systems | — | v3 |
| Dynatrace | O*NET model-assisted provisional | — | O*NET |
| Elasticsearch | Databases | — | v3 |
| ELK (exact case) | Development tools and methods | — | Groq (auto, provisional) |
| eMASS | O*NET model-assisted provisional | — | O*NET |
| EMR | Cloud and systems | EMRs | Groq (auto, provisional) |
| Entra ID | Cloud and systems | — | Groq (auto, provisional) |
| Figma | Web and mobile | — | v5 base (new) |
| Firebase | Cloud and systems | — | Groq (auto, provisional) |
| Firewalls | Networks and security | Firewall configuration | v3 |
| Gemini | Data and AI | — | Groq (auto, provisional) |
| Git | Delivery and testing | — | v3 |
| GitHub | Delivery and testing | — | v3 |
| GitHub Actions | Delivery and testing | — | v3 |
| GitHub Copilot | Development tools and methods | — | Groq (auto, provisional) |
| GitLab | Delivery and testing | — | v3 |
| GitLab CI | Delivery and testing | GitLab-CI, GitLab CI/CD | Groq (auto, provisional) |
| Google Analytics | O*NET model-assisted provisional | — | O*NET |
| Google Cloud | Cloud and systems | GCP, Google Cloud Platform | v3 |
| Google Kubernetes Engine | Cloud and systems | GKE | Groq (auto, provisional) |
| Google Tag Manager | O*NET model-assisted provisional | — | O*NET |
| Gradle | O*NET model-assisted provisional | — | O*NET |
| Grafana | Cloud and systems | — | v5 base (new) |
| gRPC | Backend frameworks | — | Groq (auto, provisional) |
| Helm (exact case) | Cloud and systems | — | Groq (auto, provisional) |
| Hugging Face | O*NET model-assisted provisional | — | O*NET |
| Jenkins | Delivery and testing | — | v3 |
| JFrog Artifactory | O*NET model-assisted provisional | — | O*NET |
| Jira | Development tools and methods | — | v3 |
| JMeter | Delivery and testing | — | Groq (auto, provisional) |
| Kali Linux | Networks and security | — | v5 base (new) |
| Kinesis (exact case) | Cloud and systems | — | Groq (auto, provisional) |
| Kubeflow | O*NET model-assisted provisional | — | O*NET |
| Kubernetes | Cloud and systems | K8s | v3 |
| Linux | Cloud and systems | — | v3 |
| Looker | Data and AI | — | v5 base (new) |
| M-Pesa API | Web and mobile | Daraja API, M-Pesa Daraja, MPesa API, Mpesa API | v5 base (new) |
| MariaDB | Databases | — | v3 |
| Maven | Development tools and methods | — | Groq (auto, provisional) |
| Metasploit | O*NET model-assisted provisional | — | O*NET |
| Microsoft 365 | Productivity and business systems | — | Groq (auto, provisional) |
| Microsoft Defender | Networks and security | — | Groq (auto, provisional) |
| Microsoft Dynamics | Productivity and business systems | — | v3 |
| Microsoft Excel | Data and AI | Excel | v3 |
| Microsoft Fabric | Data and AI | — | Groq (auto, provisional) |
| Microsoft Office | Productivity and business systems | Microsoft Office applications, Microsoft Office Suite, Microsoft office Suites, MS Office | v3 |
| Microsoft Outlook (exact case) | Productivity and business systems | Outlook | Groq (auto, provisional) |
| Microsoft Sentinel | Networks and security | — | Groq (auto, provisional) |
| Microsoft SQL Server | Databases | MS SQL, MSSQL, MS SQL Server, SQL Server | v3 |
| Microsoft Visual Studio | Development tools and methods | Visual Studio | v3 |
| Microsoft Word (exact case) | Productivity and business systems | Word | Groq (auto, provisional) |
| MicroStrategy | O*NET model-assisted provisional | — | O*NET |
| Minitab | O*NET model-assisted provisional | — | O*NET |
| Mlflow | O*NET model-assisted provisional | — | O*NET |
| MongoDB | Databases | — | v3 |
| MySQL | Databases | — | v3 |
| Nagios | O*NET model-assisted provisional | — | O*NET |
| Neo4j | O*NET model-assisted provisional | — | O*NET |
| Nessus | Networks and security | — | v5 base (new) |
| Nginx | Cloud and systems | — | v3 |
| Nmap | O*NET model-assisted provisional | — | O*NET |
| Odoo | Productivity and business systems | — | v5 base (new) |
| Okta | Networks and security | — | Groq (auto, provisional) |
| OpenSearch | Data and AI | — | Groq (auto, provisional) |
| OpenStack | Cloud and systems | — | v3 |
| Oracle Database | Databases | Oracle DB, Oracle RDBMS | v3 |
| Oracle Integration Cloud | Cloud and systems | — | v3 |
| Pinecone | Data and AI | — | Groq (auto, provisional) |
| PostgreSQL | Databases | Postgres | v3 |
| Postman | O*NET model-assisted provisional | — | O*NET |
| Power Apps | Productivity and business systems | — | Groq (auto, provisional) |
| Power Automate | Productivity and business systems | — | Groq (auto, provisional) |
| Power BI | Data and AI | PowerBI, Microsoft Power BI | v3 |
| Power Platform | Productivity and business systems | Power Platforms | Groq (auto, provisional) |
| Power Query | Data and AI | — | v3 |
| Prometheus | O*NET model-assisted provisional | — | O*NET |
| Pulumi | Cloud and systems | — | Groq (auto, provisional) |
| Puppet (exact case) | Development tools and methods | — | Groq (auto, provisional) |
| QNX | O*NET model-assisted provisional | — | O*NET |
| RabbitMQ | O*NET model-assisted provisional | — | O*NET |
| RDS | Databases | — | Groq (auto, provisional) |
| Red Hat Enterprise Linux | O*NET model-assisted provisional | — | O*NET |
| Red Hat OpenShift | O*NET model-assisted provisional | OpenShift | O*NET |
| Redis | Databases | — | v3 |
| SageMaker | Cloud and systems | — | Groq (auto, provisional) |
| Salesforce | Productivity and business systems | — | v3 |
| SAP | Productivity and business systems | SAP ERP | v5 base (new) |
| SAS | Data and AI | — | v3 |
| ServiceNow | O*NET model-assisted provisional | — | O*NET |
| SharePoint | Productivity and business systems | — | Groq (auto, provisional) |
| SIEM | Networks and security | — | v3 |
| Snowflake | O*NET model-assisted provisional | — | O*NET |
| SolarWinds | O*NET model-assisted provisional | — | O*NET |
| SonarQube | O*NET model-assisted provisional | — | O*NET |
| Splunk | Networks and security | — | v5 base (new) |
| SPSS | Data and AI | — | v3 |
| SQL Server Analysis Services | Data and AI | SSAS | v3 |
| SQL Server Integration Services | Data and AI | SSIS | v3 |
| SQL Server Reporting Services | Data and AI | SSRS | v3 |
| SQLite | Databases | — | v3 |
| Stata | Data and AI | — | v3 |
| Swagger (exact case) | Development tools and methods | — | Groq (auto, provisional) |
| Tableau | Data and AI | — | v3 |
| Tcpdump | O*NET model-assisted provisional | — | O*NET |
| Terraform | Cloud and systems | — | v3 |
| Ubuntu | O*NET model-assisted provisional | — | O*NET |
| Unity Catalog | Data and AI | — | Groq (auto, provisional) |
| Unix | Cloud and systems | — | v3 |
| Visual Studio Code | Delivery and testing | VS Code, VSCode | v5 base (new) |
| VMware | Cloud and systems | — | v3 |
| Web application firewall | Networks and security | WAF | v3 |
| webpack | O*NET model-assisted provisional | — | O*NET |
| Windows | Cloud and systems | Microsoft Windows | v3 |
| Windows Server | Cloud and systems | Microsoft Windows Server | v3 |
| Wireshark | O*NET model-assisted provisional | — | O*NET |
| WordPress | O*NET model-assisted provisional | — | O*NET |
| Workday (exact case) | Productivity and business systems | — | Groq (auto, provisional) |
| Xcode | O*NET model-assisted provisional | — | O*NET |
| Zabbix | O*NET model-assisted provisional | — | O*NET |

## Languages (31)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| Bash | Languages | Bash scripting | v3 |
| Bicep | Cloud and systems | — | Groq (auto, provisional) |
| C | Languages | C programming | v3 |
| C# | Languages | C Sharp, CSharp | v3 |
| C++ | Languages | CPP, C/C++ | v3 |
| CSS | Web and mobile | CSS3 | v3 |
| Dart | Languages | — | v3 |
| Go | Languages | Golang | v3 |
| Groovy (exact case) | Languages | — | Groq (auto, provisional) |
| HTML | Web and mobile | HTML5 | v3 |
| Java | Languages | — | v3 |
| JavaScript | Languages | Java Script | v3 |
| Kotlin | Languages | — | v3 |
| MATLAB | Languages | — | Groq (auto, provisional) |
| Perl | Languages | — | v3 |
| PHP | Languages | — | v3 |
| PL/SQL | Databases | PLSQL, Oracle PL/SQL | v3 |
| PowerShell | Languages | — | v3 |
| Python | Languages | — | v3 |
| R | Languages | R programming | v3 |
| Ruby | Languages | — | v3 |
| Rust | Languages | — | v3 |
| Sass | Web and mobile | SCSS | v3 |
| Scala | Languages | — | v3 |
| SQL | Databases | SQL databases, SQL Database | v3 |
| Swift | Languages | — | v3 |
| T-SQL | Databases | Transact-SQL | v3 |
| TypeScript | Languages | — | v3 |
| UNIX Shell | O*NET model-assisted provisional | — | O*NET |
| Verilog | O*NET model-assisted provisional | — | O*NET |
| XML | Languages | — | Groq (auto, provisional) |

## Frameworks & libraries (60)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| .NET | Backend frameworks | DotNet, .NET Core, NET Core | v3 |
| Angular | Web and mobile | — | v3 |
| AngularJS | Web and mobile | Angular.js, Angular JS | v3 |
| Apache Flink | Data and AI | Flink | Groq (auto, provisional) |
| Appium | O*NET model-assisted provisional | — | O*NET |
| ASP.NET | Backend frameworks | ASP.NET Core | v3 |
| AutoGen | Data and AI | — | Groq (auto, provisional) |
| Bootstrap | Web and mobile | — | v3 |
| Cypress | Delivery and testing | — | v3 |
| Django | Backend frameworks | — | v3 |
| Entity Framework | Backend frameworks | EF Core | v3 |
| Express.js | Backend frameworks | ExpressJS | v3 |
| FastAPI | Backend frameworks | — | v3 |
| Flask | Backend frameworks | — | v3 |
| Flutter | Web and mobile | — | v3 |
| Hibernate | Backend frameworks | — | v3 |
| J2EE | Backend frameworks | — | Groq (auto, provisional) |
| Jest | Delivery and testing | — | v3 |
| Jetpack | Development tools and methods | — | Groq (auto, provisional) |
| Jetpack Compose (exact case) | Web and mobile | — | Groq (auto, provisional) |
| jQuery | Web and mobile | — | v3 |
| JUnit | Delivery and testing | — | v3 |
| Keras | O*NET model-assisted provisional | — | O*NET |
| Langchain | O*NET reviewed software | — | O*NET |
| LangGraph | Data and AI | — | Groq (auto, provisional) |
| Laravel | Backend frameworks | — | v3 |
| LlamaIndex | Data and AI | — | Groq (auto, provisional) |
| NestJS | Backend frameworks | Nest.js | v3 |
| Next.js | Web and mobile | NextJS | v3 |
| Node.js | Backend frameworks | NodeJS, Node JS | v3 |
| NumPy | Data and AI | — | v3 |
| NUnit | O*NET model-assisted provisional | — | O*NET |
| OpenGL | O*NET model-assisted provisional | — | O*NET |
| pandas | Data and AI | — | v3 |
| Playwright | Delivery and testing | — | v3 |
| PySpark | Data and AI | — | v3 |
| pytest | Delivery and testing | — | v3 |
| PyTorch | Data and AI | — | v3 |
| React | Web and mobile | ReactJS, React.js, React JS | v3 |
| React Native | Web and mobile | — | v3 |
| Redux (exact case) | Web and mobile | — | Groq (auto, provisional) |
| REST Assured | O*NET model-assisted provisional | — | O*NET |
| Robot Framework | O*NET model-assisted provisional | — | O*NET |
| Ruby on Rails | Backend frameworks | Rails | v3 |
| scikit-learn | Data and AI | sklearn | v3 |
| SciPy | O*NET model-assisted provisional | — | O*NET |
| Selenium | Delivery and testing | — | v3 |
| Spring Boot | Backend frameworks | — | v3 |
| Spring Framework | Backend frameworks | Spring | v3 |
| SQLAlchemy | Backend frameworks | — | v3 |
| Svelte | Web and mobile | — | v3 |
| SwiftUI | Web and mobile | — | Groq (auto, provisional) |
| Tailwind CSS | Web and mobile | Tailwind | v3 |
| TensorFlow | Data and AI | — | v3 |
| TensorFlow Lite | Data and AI | — | Groq (auto, provisional) |
| TestNG | O*NET model-assisted provisional | — | O*NET |
| UIKit | Web and mobile | — | Groq (auto, provisional) |
| Vue | Web and mobile | VueJS, Vue.js, Vue JS | v3 |
| XGBoost | O*NET model-assisted provisional | — | O*NET |
| Yii | Web frameworks | — | v3 |

## Skill areas (35)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| AI-assisted development tools | Data and AI | — | Groq (auto, provisional) |
| Android development | Web and mobile | Android | v3 |
| Computer networking | Networks and security | Network administration, networking | v3 |
| Computer vision | Data and AI | — | v3 |
| Cybersecurity | Networks and security | Cyber security | v3 |
| Data analysis | Data and AI | — | v3 |
| Data engineering | Data and AI | data-engineering | Groq (auto, provisional) |
| Data mining | Data and AI | — | v3 |
| Data modelling | Data and AI | Data modeling | v3 |
| Data science | Data and AI | — | Groq (auto, provisional) |
| Data warehousing | Data and AI | Data warehouse, data warehousing concepts, data warehousing concept | v3 |
| DevSecOps | Delivery and testing | — | Groq (auto, provisional) |
| ETL | Data and AI | Extract transform load | v3 |
| feature engineering | Data and AI | — | Groq (auto, provisional) |
| iOS development | Web and mobile | iOS | v3 |
| IT end-user support | Cloud and systems | ICT end-user support, Helpdesk, IT support | v3 |
| Machine learning | Data and AI | — | v3 |
| Natural language processing | Data and AI | NLP | v3 |
| Network security | Networks and security | — | Groq (auto, provisional) |
| Network segmentation | Networks and security | — | Groq (auto, provisional) |
| Patch management | Networks and security | — | v3 |
| Penetration testing | Networks and security | Pen testing | v3 |
| Query optimization | Databases | — | Groq (auto, provisional) |
| schema design | Software concepts | — | Groq (auto, provisional) |
| secrets management | Software concepts | — | Groq (auto, provisional) |
| Secure coding practices | Software concepts | secure-coding practices | Groq (auto, provisional) |
| Security engineering | Software concepts | — | Groq (auto, provisional) |
| Statistics | Data and AI | — | v3 |
| Systems administration | Cloud and systems | System administration | v3 |
| systems engineering | Software concepts | — | Groq (auto, provisional) |
| Threat modeling | Software concepts | — | Groq (auto, provisional) |
| Troubleshooting | Cloud and systems | — | v3 |
| Unit testing | Delivery and testing | Unit tests | v3 |
| USSD development | Web and mobile | USSD | v5 base (new) |
| Vulnerability Management | Software concepts | — | Groq (auto, provisional) |

## Concepts & principles (71)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| AJAX | O*NET model-assisted provisional | — | O*NET |
| Algorithms | Software concepts | — | v3 |
| API design | Software concepts | — | v5 base (new) |
| BGP | Networks and security | — | Groq (auto, provisional) |
| Clean Architecture | Software concepts | — | Groq (auto, provisional) |
| Cloud computing | Cloud and systems | — | v5 base (new) |
| Conditional Access | Networks and security | — | Groq (auto, provisional) |
| Containerization | Cloud and systems | Containerisation | v5 base (new) |
| Coroutines | Software concepts | — | Groq (auto, provisional) |
| DAST | Software concepts | — | Groq (auto, provisional) |
| Data lakes | Data and AI | Data Lake | Groq (auto, provisional) |
| Data structures | Software concepts | — | v3 |
| Databases | Databases | — | v3 |
| Design patterns | Software concepts | — | v3 |
| DHCP | Networks and security | — | Groq (auto, provisional) |
| Distributed systems | Software concepts | — | v5 base (new) |
| DNS | Networks and security | — | v3 |
| Domain-driven design | Software concepts | DDD, Domain driven design | v5 base (new) |
| enterprise architecture | Software concepts | enterprise architectures | Groq (auto, provisional) |
| Event-driven architecture | Software concepts | Event driven architecture | v5 base (new) |
| Failure modes | Software concepts | — | Groq (auto, provisional) |
| FedRAMP | Cloud and systems | — | Groq (auto, provisional) |
| GDPR | Software concepts | — | Groq (auto, provisional) |
| GenAI | Data and AI | — | Groq (auto, provisional) |
| Generative AI | Data and AI | — | Groq (auto, provisional) |
| GraphQL | Software concepts | — | v3 |
| HIPAA | Software concepts | — | Groq (auto, provisional) |
| Identity and access management | Networks and security | IAM | v5 base (new) |
| ISO 13485 | Software concepts | — | Owner correction |
| ISO 9001 | Software concepts | ISO-9001 | Groq (auto, provisional) |
| ISO/IEC 27001 | Networks and security | ISO 27001 | v5 base (new) |
| JSON | Software concepts | — | Groq (auto, provisional) |
| Large language models | Data and AI | LLMs, LLM | Groq (auto, provisional) |
| Least privilege | Networks and security | least-privilege | Groq (auto, provisional) |
| LLM APIs | Data and AI | LLM API | Groq (auto, provisional) |
| Microservices | Software concepts | — | v3 |
| Microservices Architecture | O*NET model-assisted provisional | — | O*NET |
| MITRE ATT&CK | Networks and security | MITRE ATT | Groq (auto, provisional) |
| Model Context Protocol (exact case) | Data and AI | MCP | Owner correction |
| MVVM | Software concepts | — | Groq (auto, provisional) |
| NIST | Software concepts | NIST CSF | Groq (auto, provisional) |
| NIST 800-53 | Networks and security | — | Groq (auto, provisional) |
| NoSQL databases | Databases | NO SQL databases, NoSQL | v3 |
| OAuth | Networks and security | OAuth2, OAuth 2.0 | v3 |
| Object-oriented programming | Software concepts | OOP, Object Oriented Programming, object-oriented design, Object oriented design | v3 |
| Object-relational mapping | Software concepts | ORM, Object Relational Mapping | v3 |
| OpenTelemetry | Delivery and testing | — | Groq (auto, provisional) |
| OWASP Top 10 | Networks and security | OWASP | v5 base (new) |
| PCI DSS | Software concepts | PCI-DSS | Groq (auto, provisional) |
| Platform as a service | Cloud and systems | PaaS, PaaS platforms | v3 |
| RBAC | Software concepts | — | Groq (auto, provisional) |
| reinforcement learning | Data and AI | — | Groq (auto, provisional) |
| Relational databases | Databases | Relational database | v3 |
| REST APIs | Software concepts | RESTful, REST API, RESTful APIs | v3 |
| RESTful API | O*NET model-assisted provisional | — | O*NET |
| Retrieval Augmented Generation (exact case) | Data and AI | RAG, RAGs, RAG architectures, RAG architecture, RAG pipelines | Groq (auto, provisional) |
| SAST | Software concepts | — | Groq (auto, provisional) |
| security architecture | Software concepts | security architectures | Groq (auto, provisional) |
| Serverless computing | Cloud and systems | Serverless | v5 base (new) |
| SLOs | Software concepts | SLO | Groq (auto, provisional) |
| SOAP | Software concepts | — | v3 |
| SOAR (exact case) | Networks and security | — | Groq (auto, provisional) |
| Software architecture | Software concepts | — | v5 base (new) |
| Software Composition Analysis | Delivery and testing | SCA | Groq (auto, provisional) |
| SOLID principles | Software concepts | SOLID design principles | v5 base (new) |
| System design | Software concepts | Systems design | v5 base (new) |
| TCP/IP | Networks and security | TCP IP | v3 |
| Version control | Software concepts | Source control | v5 base (new) |
| Virtualization | Software concepts | — | Groq (auto, provisional) |
| VLANs | Networks and security | VLAN | Groq (auto, provisional) |
| Zero trust | Networks and security | Zero Trust architecture | v5 base (new) |

## Methodologies (17)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| Agile development | Delivery and testing | Agile, Agile methodology, Agile ceremonies, Agile/Scrum, agile development methodologies, Agile methodologies | v3 |
| Behaviour-driven development | Delivery and testing | BDD, Behavior-driven development, Behaviour driven development, Behavior driven development | v5 base (new) |
| CI/CD | Delivery and testing | CI CD, CI/CD pipelines, CI/CD pipeline, CI/CD-pipelines, CI/CD-pipeline, CI/CD tools, CI/CD-tools | v3 |
| Continuous delivery | Delivery and testing | — | v3 |
| Continuous integration | Delivery and testing | — | v3 |
| DevOps | Delivery and testing | DevOps practices | v5 base (new) |
| GitOps | Cloud and systems | — | v5 base (new) |
| Infrastructure as code | Cloud and systems | IaC | v5 base (new) |
| ITIL | Project and service management | ITIL framework | v5 base (new) |
| Kanban | Delivery and testing | — | v5 base (new) |
| MLOps | Data and AI | — | v5 base (new) |
| PRINCE2 | Project and service management | — | v5 base (new) |
| Scaled Agile Framework | Delivery and testing | SAFe Agile | v5 base (new) |
| Scrum | Delivery and testing | — | v3 |
| Software development life cycle | Delivery and testing | SDLC, Software development lifecycle | v5 base (new) |
| Test-driven development | Delivery and testing | TDD, Test driven development | v5 base (new) |
| Waterfall | Delivery and testing | Waterfall methodology | v5 base (new) |

## Certifications (37)

| Term | Domain | Aliases | Source |
|---|---|---|---|
| AWS certification | Cloud and systems | AWS certified, AWS certifications | v5 base (new) |
| AWS Certified Cloud Practitioner | Cloud and systems | AWS Cloud Practitioner | v5 base (new) |
| AWS Certified Developer | Cloud and systems | AWS Developer Associate | v5 base (new) |
| AWS Certified Solutions Architect | Cloud and systems | AWS Solutions Architect Associate, AWS Solutions Architect Professional | v5 base (new) |
| CCIE | Networks and security | Cisco Certified Internetwork Expert | v5 base (new) |
| CCNA | Networks and security | Cisco Certified Network Associate | v5 base (new) |
| CCNP | Networks and security | Cisco Certified Network Professional | v5 base (new) |
| CCSP | Software concepts | — | Groq (auto, provisional) |
| Certified Ethical Hacker | Networks and security | CEH | v5 base (new) |
| Certified Information Systems Auditor | Networks and security | CISA certification, CISA certified | v5 base (new) |
| Certified Kubernetes Administrator | Cloud and systems | CKA | v5 base (new) |
| Certified Kubernetes Application Developer | Cloud and systems | CKAD | v5 base (new) |
| Certified ScrumMaster | Delivery and testing | Certified Scrum Master, CSM certification, Professional Scrum Master, PSM I | v5 base (new) |
| CISM | Networks and security | Certified Information Security Manager | v5 base (new) |
| CISSP | Networks and security | Certified Information Systems Security Professional | v5 base (new) |
| CompTIA A+ | Networks and security | — | v5 base (new) |
| CompTIA CySA+ | Networks and security | CySA+ | v5 base (new) |
| CompTIA Network+ | Networks and security | Network+ | v5 base (new) |
| CompTIA Security+ | Networks and security | Security+ | v5 base (new) |
| GIAC certification | Networks and security | GIAC certified, GIAC | v5 base (new) |
| Google Cloud certification | Cloud and systems | Google Cloud certified, GCP certification | v5 base (new) |
| Google Cloud Professional Cloud Architect | Cloud and systems | Professional Cloud Architect | v5 base (new) |
| Google Data Analytics Professional Certificate | Data and AI | Google Data Analytics Certificate | v5 base (new) |
| HashiCorp Certified: Terraform Associate | Cloud and systems | Terraform Associate | v5 base (new) |
| ITIL certification | Project and service management | ITIL Foundation, ITIL 4 Foundation, ITIL certified, ITIL v3 Foundation | v5 base (new) |
| Microsoft Azure certification | Cloud and systems | Azure certification, Azure certified, Azure certifications | v5 base (new) |
| Microsoft certification | Cloud and systems | Microsoft Certified, MCSE, MCSA | v5 base (new) |
| Microsoft Certified: Azure Administrator Associate | Cloud and systems | AZ-104, Azure Administrator Associate | v5 base (new) |
| Microsoft Certified: Azure Data Engineer Associate | Data and AI | DP-203, Azure Data Engineer Associate | v5 base (new) |
| Microsoft Certified: Azure Fundamentals | Cloud and systems | AZ-900, Azure Fundamentals | v5 base (new) |
| Microsoft Certified: Azure Solutions Architect Expert | Cloud and systems | AZ-305, Azure Solutions Architect Expert | v5 base (new) |
| Microsoft Certified: Power BI Data Analyst Associate | Data and AI | PL-300, Power BI Data Analyst Associate | v5 base (new) |
| Oracle certification | Cloud and systems | Oracle Certified Professional, Oracle Certified Associate | v5 base (new) |
| OSCP | Networks and security | Offensive Security Certified Professional | v5 base (new) |
| PRINCE2 certification | Project and service management | PRINCE2 Foundation, PRINCE2 Practitioner, PRINCE2 certified | v5 base (new) |
| Project Management Professional | Project and service management | PMP | v5 base (new) |
| Salesforce certification | Productivity and business systems | Salesforce certified | v5 base (new) |
