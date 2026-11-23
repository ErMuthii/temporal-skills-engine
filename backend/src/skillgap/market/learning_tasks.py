"""Conservative, source-grounded task signals for tracked technical skills."""

import re
from dataclasses import dataclass

from skillgap.market.learning_activities import Activity, activities_at_mention

VERSION = "learning-tasks/v3"

# Stay within a short phrase. Commas and conjunctions frequently introduce unrelated tools.
WORDS = r"(?:\s+(?!(?:and|or|but|while|using|with|on)\b)[\w/-]+){0,3}\s+"
ALTERNATIVE = re.compile(
    r"\b(?:or|alternatively|one of|any of|not required|no experience|do not|does not|without)\b|"
    r"\b(?:AWS|GCP|Azure)\s*/\s*(?:AWS|GCP|Azure)\b|"
    r"\b(?:Python|Java|Go|R|SQL|Scala|JavaScript|PowerShell|Bash)"
    r"\s*/\s*(?:Python|Java|Go|R|SQL|Scala|JavaScript|PowerShell|Bash)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    practice: str
    pattern: re.Pattern[str]


def _task(task_id: str, title: str, practice: str, pattern: str) -> Task:
    return Task(task_id, title, practice, re.compile(rf"\b(?:{pattern})\b", re.IGNORECASE))


AZURE = r"(?:Microsoft )?Azure"
VM = rf"{AZURE}\s+(?:Virtual Machines?|VMs?)"
FUNCTION = rf"{AZURE}\s+Functions"
PIPELINE = rf"{AZURE}\s+DevOps\s+Pipelines?|{AZURE}\s+Pipelines?"
PYTHON = r"using\s+Python|with\s+Python|in\s+Python"
AWS = r"(?:AWS|Amazon Web Services(?:\s+\(AWS\))?)"
AWS_SCOPE = rf"(?:on|in|with|using|across)\s+{AWS}"
AWS_SERVICE = r"(?:AWS|Amazon)"
AWS_INFRASTRUCTURE = r"(?:(?:cloud|data|application|platform)\s+)?infrastructure"
INFRA_ACTION = r"(?:provision|manag|operat|maintain|automat|build|design|architect)\w*"
AWS_IAC = r"(?:infrastructure as code|IaC)"
TASKS = {
    "skill:aws": (
        _task(
            "aws-infrastructure",
            "Provision and manage AWS infrastructure",
            "Provision a small test environment in AWS, document how its resources connect, "
            "and practise tearing it down.",
            rf"{INFRA_ACTION}{WORDS}{AWS}\s+{AWS_INFRASTRUCTURE}|"
            rf"{INFRA_ACTION}{WORDS}{AWS_INFRASTRUCTURE}\s+{AWS_SCOPE}|"
            rf"{INFRA_ACTION}{WORDS}{AWS}\s+(?:cloud\s+)?(?:environments?|platforms?)",
        ),
        _task(
            "aws-infrastructure-as-code",
            "Manage AWS infrastructure as code",
            "Define a test environment as code and review the plan before applying it.",
            rf"{AWS_IAC}(?:\s+\(IaC\))?\s+(?:{AWS_SCOPE}|utili[sz]ing\s+{AWS})|"
            rf"{AWS}\s+{AWS_INFRASTRUCTURE}\s+(?:using|with)\s+"
            r"(?:Terraform|CloudFormation|(?:AWS\s+)?CDK)|"
            rf"{AWS_SCOPE}\s+{AWS_IAC}",
        ),
        _task(
            "aws-serverless",
            "Build serverless applications on AWS",
            "Build a small Lambda function triggered by a test event and inspect its logs.",
            rf"serverless\s+(?:architectures?|applications?|workloads?|solutions?)\s+{AWS_SCOPE}|"
            rf"(?:build|creat|develop|deploy|maintain|implement)\w*{WORDS}"
            rf"{AWS_SERVICE}\s+Lambda(?:\s+functions?)?|"
            rf"{AWS_SERVICE}\s+Lambda\s+for\s+(?:serverless|event-driven)\s+"
            r"(?:functions?|architectures?|applications?|workloads?|solutions?)",
        ),
        _task(
            "aws-data-pipelines",
            "Build data pipelines on AWS",
            "Build an AWS pipeline that ingests, transforms and validates a sample file.",
            rf"(?:ETL|ELT|data)\s+pipelines?\s+{AWS_SCOPE}|"
            rf"(?:build|creat|develop|design|maintain|deploy)\w*{WORDS}"
            rf"{AWS}[-\s]+(?:based\s+|native\s+)?(?:data|ETL|ELT)\s+pipelines?",
        ),
        _task(
            "aws-deployment",
            "Deploy and operate applications on AWS",
            "Deploy a sample app to a test environment and verify that it starts and responds.",
            rf"(?:deploy|operat|host)\w*{WORDS}(?:applications?|apps?|services?|workloads?)"
            rf"\s+{AWS_SCOPE}",
        ),
        _task(
            "aws-ec2",
            "Deploy and manage Amazon EC2 instances",
            "Run a small test app on an EC2 instance and practise checking its status.",
            rf"(?:deploy|provision|configur|manag|monitor)\w*{WORDS}"
            rf"{AWS_SERVICE}\s+EC2(?:\s+instances?)?|"
            rf"(?:deploy|host)\w*{WORDS}(?:applications?|apps?|services?|workloads?)"
            rf"\s+on\s+{AWS_SERVICE}\s+EC2",
        ),
        _task(
            "aws-containers",
            "Deploy and manage container workloads on AWS",
            "Deploy a small containerised app to a test environment and check its health.",
            rf"(?:deploy|operat|manag|maintain|configur)\w*{WORDS}"
            rf"(?:Kubernetes\s+(?:clusters?|environments?)|container(?:i[sz]ed)?\s+workloads?)"
            rf"\s+{AWS_SCOPE}|(?:deploy|operat|manag|maintain|configur)\w*{WORDS}"
            rf"{AWS_SERVICE}\s+(?:EKS|ECS)(?:\s+clusters?)?",
        ),
        _task(
            "aws-object-storage",
            "Store and retrieve data with Amazon S3",
            "Store a sample file in a test bucket and verify an application can read it.",
            rf"(?:store|upload|retriev|ingest|writ)\w*{WORDS}(?:files?|data|objects?)"
            rf"\s+(?:in|from|to|using|with)\s+{AWS_SERVICE}\s+S3|"
            rf"{AWS_SERVICE}\s+S3\s+for\s+(?:object storage|file storage|storing data)",
        ),
        _task(
            "aws-monitoring",
            "Monitor AWS workloads",
            "Create a health dashboard and configure an alert for a failed check.",
            rf"(?:monitor|troubleshoot|observ)\w*{WORDS}{AWS}[-\s]+"
            r"(?:environments?|workloads?|services?|resources?|based\s+pipelines?)|"
            rf"{AWS_SERVICE}\s+CloudWatch\s+(?:for|to)\s+(?:monitor|alert|track|observ)\w*",
        ),
    ),
    "skill:sql": (
        _task(
            "sql-queries",
            "Write and optimise SQL queries",
            "Join two tables, then inspect the query plan and test an index.",
            rf"(?:writ|develop|build|creat|optimi[sz]|tun)\w*{WORDS}"
            rf"(?:advanced\s+|complex\s+)?SQL\s+queries|SQL\s+query\s+(?:tuning|optimi[sz]ation)",
        ),
        _task(
            "sql-transform",
            "Transform data with SQL",
            "Use a common table expression to clean and aggregate a small dataset.",
            r"(?:develop|build|writ)\w*\s+(?:(?:advanced|complex)\s+)?SQL\s+transformations|"
            r"transform\w*\s+(?:raw\s+)?data\s+(?:using|in|with)\s+SQL",
        ),
    ),
    "skill:siem": (
        _task(
            "siem-alerts",
            "Monitor and triage security alerts with SIEM",
            "Review simulated alerts and record severity and escalation decisions.",
            r"(?:monitor|triag|investigat|analy[sz])\w*\s+(?:(?:and|then)\s+"
            r"(?:monitor|triag|investigat|analy[sz])\w*\s+)?SIEM\s+(?:alerts?|events?)|"
            r"(?:monitor|triag|investigat|analy[sz])\w*\s+(?:security\s+)?(?:alerts?|events?)"
            r"\s+(?:using|from|with|in|across)\s+SIEM",
        ),
        _task(
            "siem-tuning",
            "Tune SIEM alert rules",
            "Test a sample detection rule against synthetic logs and document noisy matches.",
            r"(?:writ|develop|configur|tun|creat)\w*\s+(?:SIEM\s+"
            r"(?:alerts?|detection rules?)|(?:alerts?|detection rules?)\s+in\s+SIEM)",
        ),
    ),
    "skill:azure": (
        _task(
            "azure-monitoring",
            "Monitor Azure workloads",
            "Create an Azure monitoring dashboard and set up an alert for a failing workload.",
            rf"(?:monitor|troubleshoot)\w*(?:\s+and\s+(?:maintain|manage|troubleshoot)\w*)?"
            rf"{WORDS}{AZURE}[-\s]+(?:environments?|workloads?|services?|resources?|based)"
            rf"|{AZURE}\s+Monitor\s+(?:for|to)\s+(?:alert|track|monitor|observ)"
            rf"\w*|(?:implement|configure|set up|build)\w*{WORDS}{AZURE}\s+Monitor",
        ),
        _task(
            "azure-vms",
            "Deploy or manage Azure virtual machines",
            "Deploy a small app to an Azure VM and document how to check its health.",
            rf"(?:deploy|provision|configur|manag|monitor)\w*{WORDS}(?:{VM})|"
            rf"(?:deploy|monitor)\w*{WORDS}(?:apps?|applications?|workloads?)"
            rf"\s+on\s+{VM}",
        ),
        _task(
            "azure-functions",
            "Build or deploy Azure Functions",
            "Build a function triggered by an HTTP request and practise reading its logs.",
            rf"(?:build|develop|implement|deploy|maintain)\w*{WORDS}{FUNCTION}",
        ),
        _task(
            "azure-pipelines",
            "Build or maintain Azure Pipelines",
            "Set up a pipeline that runs tests on each pull request.",
            rf"(?:build|creat|configur|manag|maintain|implement)\w*{WORDS}(?:{PIPELINE})|"
            rf"(?:CI/CD|deployment|delivery|release)\s+pipelines?\s+"
            rf"(?:using|in|with)\s+{AZURE}\s+DevOps",
        ),
    ),
    "skill:python": (
        _task(
            "python-analysis",
            "Explore and analyse data with Python",
            "Use a Python notebook to summarise a dataset and chart one finding.",
            rf"Python(?:\s+and\s+SQL)?\s+for\s+(?:exploratory\s+)?"
            rf"(?:data\s+analysis|analysing\s+data|analyzing\s+data)|"
            rf"(?:exploratory\s+)?data\s+analysis\s+(?:{PYTHON})",
        ),
        _task(
            "python-backend",
            "Build backend services with Python",
            "Build a small service that validates inputs and reads records from a database.",
            rf"Python\s+backend\s+(?:development|programming)|"
            rf"Python\s+(?:on|for)\s+the\s+backend|"
            rf"backend\s+(?:services|applications)(?:\s+and\s+services)?(?:,\s*primarily)?"
            rf"\s+(?:{PYTHON})",
        ),
        _task(
            "python-automation",
            "Automate repetitive work with Python",
            "Write a script that processes files in a folder and logs failures.",
            r"Python\s+(?:(?:scripts?|tools?|tooling)\s+)?for\s+"
            r"(?:[\w-]+\s+){0,2}automation|"
            r"automat\w*\s+(?:[\w-]+\s+){0,2}(?:using|with)\s+Python",
        ),
        _task(
            "python-data-validation",
            "Prepare or validate data with Python",
            "Write a script that checks a dataset for missing values and invalid records.",
            rf"(?:clean|validat|preprocess)\w*"
            rf"(?:\s+and\s+(?:clean|validat|preprocess)\w*)?{WORDS}(?:datasets?|data|records)"
            rf"\s+(?:{PYTHON})|"
            rf"Python\s+(?:scripts?\s+)?(?:for|to)\s+(?:clean|validat|preprocess|transform)\w*"
            rf"{WORDS}(?:datasets?|data|records)|"
            rf"Python(?:\s+and\s+SQL)?\s+for\s+data\s+"
            rf"(?:cleaning|processing|preparation|validation|transformation)|"
            rf"(?:cleaning|processing|preparing|validating|transforming)\s+data\s+"
            rf"(?:{PYTHON})",
        ),
        _task(
            "python-data-pipelines",
            "Build data pipelines with Python",
            "Build a small pipeline that reads, transforms, and loads a CSV file.",
            rf"(?:build|develop|maintain|implement)\w*{WORDS}"
            rf"(?:Python\s+(?:(?:ETL|data)\s+)?pipelines?|"
            rf"(?:ETL|data)\s+pipelines?\s+(?:{PYTHON}))|"
            rf"Python\s+for\s+(?:building|developing|maintaining)\s+(?:ETL|data)\s+pipelines?|"
            rf"(?:ETL|data)\s+pipelines?\s+(?:for\s+(?:ingestion|transformation|delivery|analysis)"
            rf"(?:,\s*(?:transformation|delivery|analysis))*"
            rf"(?:,?\s+and\s+(?:transformation|delivery|analysis))?\s+)?"
            rf"(?:using|with)\s+(?:(?:Snowflake|PySpark|Power BI)\s+and\s+)?Python",
        ),
        _task(
            "python-apis",
            "Build or maintain APIs with Python",
            "Build a small HTTP API with input validation and tests for error responses.",
            rf"(?:build|develop|maintain|implement)\w*{WORDS}"
            rf"(?:Python\s+(?:(?:REST|RESTful)\s+)?APIs?|"
            rf"(?:(?:REST|RESTful)\s+)?APIs?\s+(?:{PYTHON}))|"
            rf"Python\s+for\s+(?:building|developing|maintaining)\s+"
            rf"(?:(?:REST|RESTful)\s+)?APIs?",
        ),
    ),
}


def tasks_at_mention(
    skill_id: str, excerpt: str, start: int, end: int
) -> tuple[Task | Activity, ...]:
    """Require the task phrase itself to overlap the verified skill mention."""
    if ALTERNATIVE.search(excerpt):
        return ()
    curated = tuple(
        task
        for task in TASKS.get(skill_id, ())
        if any(
            match.start() < end and start < match.end() for match in task.pattern.finditer(excerpt)
        )
    )
    return curated or activities_at_mention(excerpt, start, end)
