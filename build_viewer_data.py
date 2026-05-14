import os
import json

base_dir = r"d:\GoldTrader-Showcase\projects"
output_file = r"d:\GoldTrader-Showcase\project_data.js"

data = {}

for project in os.listdir(base_dir):
    project_path = os.path.join(base_dir, project)
    if os.path.isdir(project_path):
        data[project] = {"files": {}}
        for root, dirs, files in os.walk(project_path):
            for file in files:
                file_path = os.path.join(root, file)
                rel_path = os.path.relpath(file_path, project_path).replace("\\", "/")
                # Only read text files
                if file.endswith(('.py', '.md', '.txt', '.json', '.yaml', '.bat', '.template')):
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            data[project]["files"][rel_path] = f.read()
                    except Exception as e:
                        print(f"Skipping {file_path}: {e}")

with open(output_file, 'w', encoding='utf-8') as f:
    f.write("const PROJECT_DATA = " + json.dumps(data) + ";\n")
    
print(f"project_data.js built successfully. Included {len(data)} projects.")
