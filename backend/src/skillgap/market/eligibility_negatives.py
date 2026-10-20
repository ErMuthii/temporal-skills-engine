"""Synthetic easy negatives: generic non-digital job titles used to correct prior shift.

Silver postings all passed the title rules, so their few non-technical examples are *hard*
negatives (a food-safety "quality assurance" inspector). A model trained on those alone has never
seen an obviously non-digital role and defaults to "technical". These titles are written by hand,
carry no description, and were not copied from any evaluation sample. They are a documented
training augmentation, reported separately from results without them.
"""

EASY_NEGATIVE_TITLES: tuple[str, ...] = (
    # Healthcare
    "Registered Nurse", "Licensed Practical Nurse", "Certified Nursing Assistant",
    "Pharmacy Technician", "Dental Hygienist", "Physical Therapist", "Medical Receptionist",
    "Home Health Aide", "Phlebotomist", "Veterinary Technician", "Occupational Therapist",
    # Retail and food service
    "Store Manager", "Retail Sales Associate", "Cashier", "Barista", "Line Cook",
    "Restaurant Server", "Shift Supervisor, Fast Food Restaurant", "Delivery Driver",
    "Bakery Associate", "Grocery Stocker", "Sous Chef", "Bartender", "Pizza Maker",
    # Logistics
    "Warehouse Associate", "Forklift Operator", "Truck Driver CDL-A", "Logistics Coordinator",
    "Dispatcher", "Shipping and Receiving Clerk", "Courier", "Package Handler",
    # Trades and manufacturing
    "Electrician", "Plumber", "HVAC Technician", "Welder", "CNC Machinist",
    "Assembly Line Operator", "Maintenance Mechanic", "Carpenter", "Construction Project Manager",
    "Civil Engineer", "Mechanical Design Engineer", "Chemical Process Operator",
    "Production Supervisor", "Laboratory Technician", "Food Safety Inspector", "Painter",
    "Heavy Equipment Operator", "Boilermaker", "Roofing Crew Member",
    # Education and social care
    "Elementary School Teacher", "Substitute Teacher", "Childcare Worker", "Social Worker",
    "Mathematics Tutor", "Librarian", "Teaching Assistant", "Youth Program Coordinator",
    # Business, admin and finance
    "Administrative Assistant", "Receptionist", "Executive Assistant", "HR Generalist",
    "Recruiter", "Accounts Payable Clerk", "Bookkeeper", "Financial Advisor",
    "Insurance Sales Agent", "Real Estate Agent", "Sales Account Executive",
    "Customer Service Representative", "Call Center Agent", "Marketing Coordinator", "Paralegal",
    "Operations Manager", "Office Manager", "Mortgage Loan Officer", "Bank Teller",
    # Hospitality and other
    "Hotel Front Desk Agent", "Housekeeper", "Security Guard", "Janitor", "Fitness Instructor",
    "Event Coordinator", "Flight Attendant", "Landscaper", "Pest Control Technician",
    "Personal Trainer", "Lifeguard", "Park Ranger",
)
