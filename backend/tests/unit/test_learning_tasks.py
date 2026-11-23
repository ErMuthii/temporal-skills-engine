import pytest

from skillgap.market.learning_tasks import tasks_at_mention
from skillgap.market.llm_merge import cybersecurity_domain_term


@pytest.mark.parametrize(
    ("skill", "source", "expected"),
    [
        ("aws", "Manage AWS infrastructure using Terraform.", "aws-infrastructure"),
        ("aws", "Build data pipelines on AWS using Glue and S3.", "aws-data-pipelines"),
        ("aws", "Build serverless applications on AWS.", "aws-serverless"),
        ("aws", "Deploy test apps on AWS EC2.", "aws-deployment"),
        ("aws", "Provision AWS EC2 instances.", "aws-ec2"),
        ("aws", "Deploy Kubernetes clusters on AWS.", "aws-containers"),
        ("aws", "Store sample files in AWS S3.", "aws-object-storage"),
        ("aws", "Monitor AWS environments.", "aws-monitoring"),
        ("aws", "Experience with AWS, Azure, or GCP.", None),
        ("aws", "AWS services include Lambda, EC2, S3, and CloudWatch.", None),
        ("aws", "Experience with AWS and building servers on Azure.", None),
        ("react", "Develop user interfaces using React.", "ui"),
        ("power bi", "Build dashboards in Power BI.", "dashboards"),
        ("terraform", "Use Terraform to provision cloud infrastructure.", "provisioning"),
        ("playwright", "Run regression tests with Playwright.", "testing"),
        ("kotlin", "Develop native Android applications with Kotlin.", "mobile-ui"),
        ("splunk", "Investigate security alerts from Splunk.", "alert-triage"),
        ("siem", "Monitor and investigate SIEM alerts.", "siem-alerts"),
        ("sql", "Write complex SQL queries.", "sql-queries"),
        ("react", "Use React or Vue for developing user interfaces.", None),
        ("kotlin", "Develop Android applications in Java. Kotlin certification.", None),
        ("react", "Use React for accessibility checks.", None),
        ("azure", "Deploy and monitor workloads on Azure Virtual Machines.", "azure-vms"),
        (
            "azure",
            "Building and maintaining CI/CD pipelines using Azure DevOps.",
            "azure-pipelines",
        ),
        ("azure", "Monitor and maintain Azure environments using dashboards.", "azure-monitoring"),
        ("azure", "Develop Azure Functions for event handling.", "azure-functions"),
        ("python", "Clean and validate incoming data using Python.", "python-data-validation"),
        ("python", "Python for data processing and scripting.", "python-data-validation"),
        ("python", "Strong proficiency in Python and SQL for data analysis.", "python-analysis"),
        (
            "python",
            "Build data pipelines for ingestion, transformation, and analysis using Python.",
            "python-data-pipelines",
        ),
        ("python", "Build REST APIs using Python.", "python-apis"),
        ("python", "Develop scalable backend services using Python.", "python-backend"),
        ("azure", "Experience with AWS, Azure, or GCP.", None),
        ("azure", "Build CI/CD pipelines using GitHub Actions, plus familiarity with Azure.", None),
        ("azure", "Deploy on AWS or Azure Virtual Machines.", None),
        ("python", "Experience with Python, data analysis and ETL.", None),
        ("python", "Develop APIs using Java, with experience in Python as a plus.", None),
        ("python", "Build REST APIs using Python or Go.", None),
        ("python", "Build REST APIs using Python/Java.", None),
        ("python", "Data analysis using Python / R / SQL.", None),
    ],
)
def test_task_patterns_require_explicit_tool_and_activity(skill, source, expected):
    start = source.casefold().index(skill)
    actual = tasks_at_mention(f"skill:{skill}", source, start, start + len(skill))
    expected_ids = {
        "Manage AWS infrastructure using Terraform.": {
            "aws-infrastructure",
            "aws-infrastructure-as-code",
        },
        "Deploy test apps on AWS EC2.": {"aws-deployment", "aws-ec2"},
    }
    assert {item.id for item in actual} == expected_ids.get(
        source, {expected} if expected else set()
    )


def test_other_occurrence_does_not_supply_the_evidence():
    source = "Build REST APIs using Python, plus a Python certification."
    start = source.rindex("Python")
    assert not tasks_at_mention("skill:python", source, start, start + len("Python"))


def test_domain_retirement_preserves_specific_security_skills():
    assert cybersecurity_domain_term({"id": "skill:cybersecurity", "name": "Cybersecurity"})
    assert cybersecurity_domain_term({"id": "llm-duplicate", "name": "Cyber-security"})
    assert not cybersecurity_domain_term({"id": "skill:siem", "name": "SIEM"})
    assert not cybersecurity_domain_term({"id": "llm-cert", "name": "Cybersecurity Certification"})
