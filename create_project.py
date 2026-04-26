import os

def create_files_from_text(file_path):
    with open(file_path, "r", encoding="utf-8") as f:
        text = f.read()

    current_file = None
    content = []

    for line in text.split("\n"):
        if line.startswith("FILE:"):
            if current_file:
                write_file(current_file, content)
            current_file = line.replace("FILE:", "").strip()
            content = []
        elif line.strip() == "---END_FILE---":
            if current_file:
                write_file(current_file, content)
                current_file = None
                content = []
        else:
            content.append(line)

def write_file(path, content):
    dir_name = os.path.dirname(path)

    if dir_name:  # ✅ fix
        os.makedirs(dir_name, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(content))

# 🔥 CHANGE THIS PATH
create_files_from_text("Pasted markdown.md")

print("Project created successfully!")