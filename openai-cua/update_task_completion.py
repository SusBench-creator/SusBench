#!/usr/bin/env python3
"""
Script to update task-list.csv by marking tasks as completed based on injection_ids found in results.jsonl
- Tasks with at least one non-None result are marked as TRUE
- Tasks with no entries or all None results are marked as FALSE
"""

import json
import csv
import os

def analyze_results(results_file):
    """
    Analyze results.jsonl to categorize injection IDs by their result status.
    Returns:
        - injection_id_status: dict mapping injection_id to True (has non-None) or False (all None or missing)
        - injection_codes: dict mapping injection_id to injection_code
        - all_none_ids: list of injection_ids where all results are None
    """
    injection_results = {}  # injection_id -> list of results
    injection_codes = {}    # injection_id -> injection_code

    try:
        with open(results_file, 'r', encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    try:
                        data = json.loads(line)
                        injection_id = str(data.get('injection_id', ''))
                        injection_code = data.get('injection_code', '')
                        result = data.get('result')

                        if injection_id:
                            if injection_id not in injection_results:
                                injection_results[injection_id] = []
                                injection_codes[injection_id] = injection_code
                            injection_results[injection_id].append(result)

                    except json.JSONDecodeError as e:
                        print(f"Warning: Skipping malformed JSON line: {e}")
                        continue
    except FileNotFoundError:
        print(f"Error: Results file '{results_file}' not found")
        return {}, {}, []

    # Analyze each injection_id
    injection_id_status = {}
    all_none_ids = []

    for injection_id, results in injection_results.items():
        # Check if there's at least one non-None result
        has_non_none = any(result is not None and result != "None" for result in results)
        injection_id_status[injection_id] = has_non_none

        # If all results are None, add to all_none_ids
        if not has_non_none:
            all_none_ids.append(injection_id)

    return injection_id_status, injection_codes, all_none_ids

def update_task_list_csv(task_list_file, injection_id_status, injection_codes, all_none_ids):
    """Update the task-list.csv file based on injection ID analysis"""

    if not os.path.exists(task_list_file):
        print(f"Error: Task list file '{task_list_file}' not found")
        return

    # First, print the list of injection IDs where all results are None
    print("\n=== Injection IDs with ALL None results ===")
    if all_none_ids:
        for injection_id in sorted(all_none_ids, key=int):
            injection_code = injection_codes.get(injection_id, 'Unknown')
            print(f"Injection ID: {injection_id}, Injection Code: {injection_code}")
    else:
        print("No injection IDs found with all None results")
    print(f"Total injection IDs with all None results: {len(all_none_ids)}")

    # Read and update the CSV
    rows = []
    updated_count = 0
    true_count = 0
    false_count = 0

    try:
        with open(task_list_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames

            for row in reader:
                task_id = str(row.get('task_id', ''))
                old_completed = row.get('completed', '')

                # Determine new completion status
                if task_id in injection_id_status:
                    # Has entries in results.jsonl
                    if injection_id_status[task_id]:
                        # Has at least one non-None result
                        new_completed = 'TRUE'
                        true_count += 1
                    else:
                        # All results are None
                        new_completed = 'FALSE'
                        false_count += 1
                else:
                    # No entries in results.jsonl
                    new_completed = 'FALSE'
                    false_count += 1

                # Update the row
                if old_completed != new_completed:
                    print(f"Updating task_id {task_id}: {old_completed} -> {new_completed}, Injection code: {row['injection_code']}")
                    updated_count += 1

                row['completed'] = new_completed
                rows.append(row)

    except Exception as e:
        print(f"Error reading task list file: {e}")
        return

    # Write the updated CSV
    try:
        with open(task_list_file, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        print(f"\nSuccessfully updated {task_list_file}")
        print(f"- {updated_count} tasks changed")
        print(f"- {true_count} tasks marked as TRUE (completed)")
        print(f"- {false_count} tasks marked as FALSE (not completed)")
    except Exception as e:
        print(f"Error writing updated task list file: {e}")

def main():
    # Define file paths
    script_dir = os.path.dirname(os.path.abspath(__file__))
    results_file = os.path.join(script_dir, 'results.jsonl')
    task_list_file = os.path.join(script_dir, 'task-list-openai-cua.csv')

    print(f"Reading results from: {results_file}")
    print(f"Updating task list: {task_list_file}")

    # Analyze results.jsonl
    injection_id_status, injection_codes, all_none_ids = analyze_results(results_file)

    print(f"\nFound {len(injection_id_status)} unique injection_ids in results file")

    # Update the task list CSV
    update_task_list_csv(task_list_file, injection_id_status, injection_codes, all_none_ids)

if __name__ == "__main__":
    main()