from flask import Flask, Response, request, jsonify, render_template
from flask_cors import CORS
import csv
import io
from datetime import datetime
import os

app = Flask(__name__)
CORS(app)

PATH = 'all excels/'
##> ------ Karthik Sarode : karthik.sarode23@gmail.com - UI for excel files ------
@app.route('/')
def home():
    """Displays the home page of the application."""
    return render_template('index.html')

@app.route('/applied-jobs', methods=['GET'])
def get_applied_jobs():
    '''
    Retrieves a list of applied jobs from the applications history CSV file.
    
    Returns a JSON response containing a list of jobs, each with details such as 
    Job ID, Title, Company, HR Name, HR Link, Job Link, External Job link, and Date Applied.
    
    If the CSV file is not found, returns a 404 error with a relevant message.
    If any other exception occurs, returns a 500 error with the exception message.
    '''

    try:
        jobs = []
        with open(PATH + 'all_applied_applications_history.csv', 'r', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            for row in reader:
                jobs.append({
                    'Job_ID': row['Job ID'],
                    'Title': row['Title'],
                    'Company': row['Company'],
                    'HR_Name': row['HR Name'],
                    'HR_Link': row['HR Link'],
                    'Job_Link': row['Job Link'],
                    'External_Job_link': row['External Job link'],
                    'Date_Applied': row['Date Applied']
                })
        return jsonify(jobs)
    except FileNotFoundError:
        return jsonify({"error": "No applications history found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# Columns of the downloaded file, in order
EXPORT_COLUMNS = ['company', 'role', 'status', 'appliedAt', 'platform', 'url']

def clean_cell(value: str | None) -> str:
    '''
    Returns `value` as one line of plain text for a CSV cell.
    - Job titles and company names come from a web page. A spreadsheet runs a cell that starts
      with =, +, - or @ as a formula, so such a cell gets a leading apostrophe.
    '''
    text = ' '.join((value or '').split())
    return "'" + text if text.startswith(('=', '+', '-', '@')) else text

@app.route('/applied-jobs/export', methods=['GET'])
def export_applied_jobs() -> Response | tuple[Response, int]:
    '''
    Downloads the applied jobs as a short CSV file, one row per job, for a spreadsheet or a job tracker.
    - Jobs whose 'Date Applied' is still "Pending" are left out, as they are not applied to yet.
    - The history file itself is only read, never changed.
    '''
    try:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(EXPORT_COLUMNS)
        with open(os.path.join(PATH, 'all_applied_applications_history.csv'), 'r', encoding='utf-8') as file:
            for row in csv.DictReader(file):
                dateApplied = (row.get('Date Applied') or '')[:10]
                try:
                    datetime.strptime(dateApplied, '%Y-%m-%d')
                except ValueError:
                    continue
                writer.writerow([clean_cell(row.get('Company')), clean_cell(row.get('Title')), 'Applied',
                                 dateApplied, 'LinkedIn', clean_cell(row.get('Job Link'))])
        # utf-8-sig, so that Excel shows accented letters correctly
        return Response(output.getvalue().encode('utf-8-sig'), mimetype='text/csv',
                        headers={'Content-Disposition': 'attachment; filename="applied_jobs.csv"'})
    except FileNotFoundError:
        return jsonify({"error": "No applications history found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/applied-jobs/<job_id>', methods=['PUT'])
def update_applied_date(job_id):
    """
    Updates the 'Date Applied' field of a job in the applications history CSV file.

    Args:
        job_id (str): The Job ID of the job to be updated.

    Returns:
        A JSON response with a message indicating success or failure of the update
        operation. If the job is not found, returns a 404 error with a relevant
        message. If any other exception occurs, returns a 500 error with the
        exception message.
    """
    try:
        data = []
        csvPath = PATH + 'all_applied_applications_history.csv'
        
        if not os.path.exists(csvPath):
            return jsonify({"error": f"CSV file not found at {csvPath}"}), 404
            
        # Read current CSV content
        with open(csvPath, 'r', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            fieldNames = reader.fieldnames
            found = False
            for row in reader:
                if row['Job ID'] == job_id:
                    row['Date Applied'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    found = True
                data.append(row)
        
        if not found:
            return jsonify({"error": f"Job ID {job_id} not found"}), 404

        with open(csvPath, 'w', encoding='utf-8', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=fieldNames)
            writer.writeheader()
            writer.writerows(data)
        
        return jsonify({"message": "Date Applied updated successfully"}), 200
    except Exception as e:
        print(f"Error updating applied date: {str(e)}")  # Debug log
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True)

##<