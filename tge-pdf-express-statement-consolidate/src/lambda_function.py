import os
import re
import json
import time
import uuid
import base64
import boto3
import requests
import numpy as np
import pandas as pd
from io import StringIO
from datetime import datetime
from PIL import Image
from botocore.exceptions import ClientError
from requests.auth import HTTPBasicAuth
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, PageBreak, Paragraph, Spacer, Table, TableStyle, Image as PlatypusImage,
    BaseDocTemplate, PageTemplate, Frame, NextPageTemplate
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from PyPDF2 import PdfReader, PdfWriter
from io import BytesIO
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.units import mm
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
import warnings
warnings.filterwarnings("ignore", category=UserWarning, module="pandas._libs.tslibs.parsers")

shared_df = None

def get_account_id():
    sts_client = boto3.client("sts")
    return sts_client.get_caller_identity()["Account"]

def get_secret(secret_name):
    client = boto3.client("secretsmanager")
    try:
        response = client.get_secret_value(SecretId=secret_name)
        return json.loads(response["SecretString"])
    except Exception as e:
        print(f"Error retrieving secret: {e}")
        raise

# def get_config():
#     account_id = get_account_id()
#     if account_id == "027057327921":
#         secret_name = "arn:aws:secretsmanager:ap-southeast-2:027057327921:secret:PDF-Express-PROD-PMoeEY"
#     elif account_id == "526578843223":
#         secret_name = "arn:aws:secretsmanager:ap-southeast-2:526578843223:secret:PDF-Express-UAT-fRnrvl"
#     else:
#         raise ValueError("Invalid account ID")
#     return get_secret(secret_name)

def get_config():
    if os.getenv("ENV", "LOCAL") == "LOCAL":
        return {
        "ENV": "UAT",
        "BUCKET": "tge-corp-owcc-staging",
        "EMAIL.ROLE": "arn:aws:iam::503095242877:role/SES-PDFExpressNoReply-LambdaCrossAccount-Role",
        "EBS.API.TOKEN.URL": "http://gefin-vgw1b2.geocidbclientsu.geocivcnmelb.oraclevcn.com:8080/ords/ordstest/oauth/token",
        "EBS.API.CLIENTID": "JMaoq7euMQbQncbDwH5H5Q..",
        "EBS.API.SECRET": "gxJrIXxY3v1PcVrwftaKhg..",
        "EBS.API.STATEMENT": "http://host.docker.internal:9999/statement",
        "EBS.API.LOG.URL": "http://host.docker.internal:9999/log",
        "CIP.TOKEN.URL": "http://host.docker.internal:9998/token",
        "CIP.CLIENTID": "55l9iimnm05cr15n94fmik5alv",
        "CIP.SECRET": "j9de4lperebth1kauc0vlhec7kc63ns9mc16kjtv72vmaqhusk",
        "CIP.URL.GET": "https://k4jpdbs5z0.execute-api.ap-southeast-2.amazonaws.com/CIP_NonProd?x=1",
        "CIP.URL.POST": "https://cip.uat.internal.myteamge.com/cip/v1/upload",
        "TEST.EMAIL": "irshad.alam@teamglobalexp.com"
        }

def sanitize_filename(value):
    return re.sub(r'[^a-zA-Z0-9_.-]', '_', str(value))

def clean_text(val):
    return str(val).replace('\n', ' ').replace('\r', ' ').strip()

pickup_directory = os.path.dirname(os.path.abspath(__file__))
logo_path = os.path.join(pickup_directory, 'logo_only.png')
eml_logo_path = os.path.join(pickup_directory, 'eml.png')
head_path = os.path.join(pickup_directory, 'head.png')
pay_path = os.path.join(pickup_directory, 'pay.png')
mark_path = os.path.join(pickup_directory, 'copy.png')
doc_path = os.path.join(pickup_directory, 'doc.png')
soc_path = os.path.join(pickup_directory, 'soc.png')
csv_path = os.path.join(pickup_directory,'printsoft_statement_mapping.csv')

# Register the font
pdfmetrics.registerFont(TTFont('Tahoma', os.path.join(pickup_directory, 'Tahoma1.ttf')))
pdfmetrics.registerFont(TTFont('Tahoma-Bold', os.path.join(pickup_directory, 'Tahoma_Bold.TTF')))

# Global variables to store token and expiry for CIP and EBS tokens
token_info = {'access_token': None, 'expiry_time': 0}
ebs_token_info = {'access_token': None, 'expiry_time': 0}

# Restore the get_ebs_access_token function and update getAPI to use it.
def get_ebs_access_token():
    """
    Retrieves an access token for EBS API using client credentials, using a cached token if still valid.
    """
    global ebs_token_info
    # Return cached token if valid
    if ebs_token_info['access_token'] and time.time() < ebs_token_info['expiry_time']:
        return ebs_token_info['access_token']
    token_url = config.get("EBS.API.TOKEN.URL")
    client_id = config.get("EBS.API.CLIENTID")
    client_secret = config.get("EBS.API.SECRET")
    try:
        headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        data = {'grant_type': 'client_credentials'}
        # print("Attempting token request to:", token_url)
        # print("Client ID:", client_id)
        # print("Headers:", headers)
        # print("Payload:", data)
        response = requests.post(token_url, headers=headers, data=data, auth=HTTPBasicAuth(client_id, client_secret))
        response.raise_for_status()
        token_data = response.json()
        # Cache the token and expiry
        ebs_token_info['access_token'] = token_data.get('access_token')
        ebs_token_info['expiry_time'] = time.time() + token_data.get('expires_in', 3600) - 60
        return ebs_token_info['access_token']
    except Exception as e:
        if hasattr(e, 'response') and e.response is not None:
            print("Token request failed with status:", e.response.status_code)
        print(f"Error retrieving EBS access token: {e}")
        raise
def getAPI(id):
    url = config.get("EBS.API.STATEMENT")
    access_token = get_ebs_access_token()
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token}"
    }
    payload = {'p_account_number': f'{id}'}
    try:
        response = requests.get(url, headers=headers, params=payload)
        response.raise_for_status()
        if not response.text.strip():
            raise ValueError("Response body is empty")
        data = StringIO(response.text)
        return data
    except requests.exceptions.HTTPError as http_err:
        print(f"HTTP error occurred: {http_err}")
        return None
    except ValueError as ve:
        print(f"Value error: {ve}")
        return None
    except Exception as err:
        print(f"An unexpected error occurred: {err}")
        return None
def encode_pdf_to_base64(pdf_path):
    """
        Encode a PDF file to a base64 string.

        :param pdf_path: Path to the PDF file
        :return: Base64 encoded string
        """
    with open(pdf_path, 'rb') as pdf_file:
        pdf_bytes = pdf_file.read()
        base64_encoded = base64.b64encode(pdf_bytes).decode('utf-8')
    return base64_encoded
def bearer_token():
    data = {
        'grant_type': 'client_credentials',
        'scope': 'cipnonprod/read',
    }
    client_id = config.get("CIP.CLIENTID")
    client_secret = config.get("CIP.SECRET")

    response = requests.post(
        url=config.get("CIP.TOKEN.URL"),
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        data=data,
        auth=HTTPBasicAuth(client_id, client_secret)
    )
    
    response_data = response.json()
    access_token = response_data.get('access_token')
    expires_in = response_data.get('expires_in')  # Time in seconds

    # Calculate the expiry time
    expiry_time = time.time() + expires_in - 60  # Token refresh 60 seconds before it expires

    return access_token, expiry_time
def get_valid_bearer_token():
    
    global token_info

    # Check if the token is expired
    if time.time() >= token_info['expiry_time']:
        # If expired or not present, generate a new token
        token_info['access_token'], token_info['expiry_time'] = bearer_token()
    
    return token_info['access_token']
def api_key(bearer_token):
    headers = {
        'Authorization': f'Bearer {bearer_token}'  # Bearer token in Authorization header
    }
    response = requests.get(url=config.get("CIP.URL.GET"),
                            headers=headers)
    
    return response.json().get('x-api-key')
def cip_upload(json_obj, api_key):
    try:
        json_output = json.dumps(json_obj)
        headers = {
            'Content-Type': 'application/json',
            'x-api-key': api_key
        }
        response = requests.post(url=config.get("CIP.URL.POST"),
                                 headers=headers,
                                 data=json_output)
        print(response.json())
        return response.status_code
    except Exception as e:
        print(f"Error posting JSON to API: {e}")
        return response.status_code
def updateEBS(id):
    update_url = config.get("EBS.API.STATEMENT")
    access_token = get_ebs_access_token()
    update_headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token}"
    }
    update_payload = {'p_account_number': f'{id}'}
    update_response = requests.post(update_url, headers=update_headers, json=update_payload)
    update_response.raise_for_status()

def updateLOG(doc_type,transId,code,str_err,batchId):
    update_url = config.get("EBS.API.LOG.URL")
    access_token = get_ebs_access_token()
    update_headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token}"
    }
    update_payload = {'record_type':f'{doc_type}',
                      'unique_id': f'{transId}',
                      'status' : f'{code}',
                      'error_message':str_err,
                      'batch_id':f'{batchId}'}
    update_response = requests.post(update_url, headers=update_headers, json=update_payload)
def add_page_numbers(input_pdf_path, output_pdf_path):
    # Read the original PDF
    reader = PdfReader(input_pdf_path)
    writer = PdfWriter()
    total_pages = len(reader.pages)

    for i, page in enumerate(reader.pages):
        # Create a PDF for the page number
        packet = BytesIO()
        # Use the same page size as your document (landscape or portrait)
        c = rl_canvas.Canvas(packet, pagesize=page.mediabox[2:])  # width, height
        page_num_text = f"Page {i+1} of {total_pages}"
        # Draw at bottom center
        width = float(page.mediabox.width)
        c.setFont("Tahoma", 6)
        #c.drawRightString(width - 1.5 * cm, 1.2 * cm, page_num_text)
        x_pos = width - 0.5 * cm
        y_pos = 2 * mm 
        c.drawRightString(x_pos, y_pos, page_num_text)
        c.save()
        packet.seek(0)

        # Merge the page number PDF onto the original page
        overlay_pdf = PdfReader(packet)
        page.merge_page(overlay_pdf.pages[0])
        writer.add_page(page)

    # Write out the new PDF
    with open(output_pdf_path, "wb") as out_f:
        writer.write(out_f)  
    

custom_headers = [
    'LE', 'ABN', 'LE_ADD', 'OU', 'TRX_DATE', 'TRX_NUM', 'TRX_AMOUNT', 'CONS_TRX_NUM',
    'DOC_TYPE', 'CUST_NAME', 'ACCOUNT_NUMBER', 'CUST_ACCT_NAME', 'CUST_SITE_NAME',
    'ADDRESS_LINE_1', 'ADDRESS_LINE_2', 'ADDRESS_LINE_3', 'ADDRESS_LINE_4', 'CITY',
    'PROVINCE', 'STATE', 'ADDRESSEE', 'COUNTRY', 'POSTAL_CODE', 'DUE_DATE',
    'PARTY_SITE_ID', 'CURRENCY_CODE', 'BUS_DESC', 'DELIVERY_MODE', 'CONTACT_NAME',
    'CONTACT_NUMBER', 'CONTACT_EMAIL', 'CONTACT_LINK', 'CUSTOMER_COMMENT',
    'LOOKUP_TEXT', 'STATIC_TEXT', 'DELIVERY', 'PRINT_OPTION', 'DD_CUST',
    'BANK_ACCOUNT_NAME', 'BANK_ACCOUNT_NUM', 'TRX_ID', 'PARTY_NUMBER', 'SITE_NUMBER',
    'TOTAL_PAYABLE', 'STATEMENT_DATE', 'BUCKET1', 'BUCKET2', 'BUCKET3', 'BUCKET4',
    'BUCKET5', 'TO_BALANCE', 'OUTSTANDING_AMT', 'STATEMENT_SITE_NAME', 'OPEN_CREDIT',
    'UNAPPLIED_PAYMENT', 'REFERENCE_NUMBER', 'STATUS', 'TRADING_ACCOUNT_NUMBER',
    'CHEQUE_REMITTANCE_ADDRESS', 'CC_FEE_TEXT', 'MESSAGE_1', 'MESSAGE_2',
    'BUSINESS_UNIT', 'TRANSACTION_TYPE', 'TEMPLATE_NAME', 'STATEMENT_FORMAT','REQUEST_ID'
]
def lambda_handler(event, context):
    global shared_df
    global config
    config = get_config()
    requestId = None
    # print(event)
    # print(">>> RAW EVENT DUMP (truncated):", json.dumps(event, indent=2)[:1500])
    # print(f"Records received: {len(event.get('Records', []))}")
    # for i, record in enumerate(event.get('Records', [])):
    #     print(f"Processing record {i+1}: messageId={record.get('messageId', 'N/A')}")
    
    for record in event['Records']:
        config = get_config()
        
        # Define global styles for PDF rendering
        styles = getSampleStyleSheet()
        
        def page2onwardsheaderlandscape(canvas, doc):
            canvas.saveState()
            page_width, page_height = landscape(A4)

            # Left logo and company info
            try:
                logo = Image.open(logo_path)
                lw, lh = logo.size
                logo_w = 5 * cm
                logo_h = logo_w * (lh / float(lw))
                y_pos = page_height - doc.topMargin - logo_h
                canvas.drawImage(logo_path, doc.leftMargin, y_pos, logo_w, logo_h, mask='auto')
            except Exception:
                pass

            # Company details text (positioned 1 cm below the logo)
            canvas.setFont("Tahoma", 8)
            canvas.setFillColor(colors.gray)
            if shared_df is not None:
                details_x = doc.leftMargin
                details_y = y_pos 
                canvas.drawString(details_x, details_y-6, f"{clean_text(shared_df.iloc[0]['LE'])} ABN:{formatted_abn}")
                canvas.drawString(details_x, details_y-18, clean_text(shared_df.iloc[0]['LE_ADD'].replace('~', ',')))

            # Right SOC logo and contact info
            try:
                soc = Image.open(soc_path)  
                sw, sh = soc.size
                soc_w = 6 * cm
                soc_h = soc_w * (sh / float(sw))
                soc_x = page_width - doc.rightMargin - soc_w - 1*cm
                soc_y = page_height - doc.topMargin - soc_h
                canvas.drawImage(soc_path, soc_x, soc_y, soc_w, soc_h, mask='auto')
            except Exception:
                pass

            # Contact info under the SOC logo
            canvas.setFont("Tahoma", 8)
            canvas.setFillColor(colors.gray)
            # Align text under the SOC image
            contact_x = soc_x
            contact_y = soc_y - 0.5 * cm  # 1 cm below the bottom of the SOC logo
            canvas.drawString(contact_x, contact_y, "Contact:Accounts Receivable")
            canvas.drawString(contact_x, contact_y - 12, "T: 1800 188 655")
            canvas.drawString(contact_x, contact_y - 24, "Click here for invoice enquiries")
            canvas.drawString(contact_x, contact_y - 36, "www.teamglobalexp.com/invoice-enquiries")

            # Statement of Account summary details (with an empty line gap)
            line_y = contact_y - 4 * cm  # 2 cm below SOC URL
            canvas.setFont("Tahoma", 9)
            canvas.setFillColor(colors.black)
            if shared_df is not None:
                
                # canvas.drawString(contact_x, line_y, f"Statement Date: {pd.to_datetime(df.iloc[0]['STATEMENT_DATE']).strftime('%d-%b-%y').upper()}")
                # canvas.drawString(contact_x, line_y - 12, f"Customer Account Number: {shared_df.iloc[0]['ACCOUNT_NUMBER']}")
                # canvas.drawString(contact_x, line_y - 24, f"Currency Code: {shared_df.iloc[0]['CURRENCY_CODE']}")
                # canvas.drawString(contact_x, line_y - 36, f"Overdue Balance: ${shared_df.iloc[0]['TOTAL_PAYABLE']:,.2f}")
                # canvas.drawString(contact_x, line_y - 48, f"Current Balance: ${shared_df.iloc[0]['BUCKET1'].sum():,.2f}")
                # canvas.drawString(contact_x, line_y - 60, f"Total Balance: ${shared_df.iloc[0]['TO_BALANCE']:,.2f}")
                table_data = [
                            ['Statement Date:', pd.to_datetime(df.iloc[0]['STATEMENT_DATE']).strftime('%d-%b-%y').upper()],
                            ['Customer Account Number:', shared_df.iloc[0]['ACCOUNT_NUMBER']],
                            ['Currency Code:', shared_df.iloc[0]['CURRENCY_CODE']],
                            ['Overdue Balance:', f"${shared_df.iloc[0]['TOTAL_PAYABLE']:,.2f}"],
                            ['Current Balance:', f"${shared_df['BUCKET1'].sum():,.2f}"],
                            ['Total Balance:', f"${shared_df.iloc[0]['TO_BALANCE']:,.2f}"]
                        ]
                table_width = doc.width * 0.4
                tbl = Table(table_data, colWidths=[table_width * 0.6, table_width * 0.4],rowHeights = 0.5*cm)
                tbl.setStyle(TableStyle([
                    ('FONTNAME',   (0, 0), (-1, -1), 'Tahoma'),
                    ('FONTSIZE',   (0, 0), (-1, -1), 8),
                    ('ALIGN',      (1, 0), (1, -1), 'RIGHT'),
                    ('TEXTCOLOR',  (0, 0), (-1, -1), colors.gray),
                    ('TEXTCOLOR',  (1, -3), (-1, -1), colors.black),
                ]))
                tbl.wrapOn(canvas, 0,0)
                tbl.drawOn(canvas,contact_x-10, line_y-40)

                #Look up Text
                pay_y = line_y - 2 * cm                  
                text = canvas.beginText(doc.leftMargin, pay_y)
                text.setFont("Tahoma", 10)
                text.setFillColor(colors.gray)
                lookup_text = shared_df.iloc[0]['LOOKUP_TEXT']
                if '<a' in lookup_text and '>' in lookup_text:
                    parts = lookup_text.split('<a')
                    text.textLine(clean_text(parts[0]))
                    try:
                        link_text = parts[1].split('>')[1].split('</a')[0]
                        text.setFillColor(colors.blue)
                        text.textLine(clean_text(link_text))
                    except Exception:
                        text.setFillColor(colors.gray)
                        text.textLine(clean_text('Invalid Link'))
                else:
                    text.textLine(clean_text(lookup_text))
                canvas.drawText(text)

                # STATIC_TEXT below                  
                pay_y2 = pay_y - 1 * cm     
                static_text = shared_df.iloc[0]['STATIC_TEXT']
                static_text_parts = []
                if '~' in static_text and '<a' in static_text:
                    try:
                        part1, part2 = static_text.split('~', 1)                        
                        static_text_parts.append(part1)
                        
                        anchor_text = part2.split('<a')[0]                        
                        static_text_parts.append(anchor_text)
                        
                        link_parts = part2.split('>')
                        link_text = link_parts[1].split('<')[0]
                        static_text_parts.append(link_text)

                        tel_text = link_parts[2] if len(link_parts) > 2 else ''
                        static_text_parts.append(tel_text)

                    except Exception:
                        canvas.drawString(doc.leftMargin,pay_y2+1*cm,clean_text(static_text))
                else:
                    canvas.drawString(doc.leftMargin,pay_y2+1*cm,clean_text(static_text))
                # print(static_text_parts)
                part_text = static_text_parts[0] + ',' + static_text_parts[1]                         
                part1Len = canvas.stringWidth(part_text, "Tahoma", 10)

                canvas.setFillColor(colors.grey)
                canvas.setFont("Tahoma", 10)                  
                canvas.drawString(doc.leftMargin,pay_y2,part_text)

                canvas.setFillColor(colors.blue)
                canvas.drawString(doc.leftMargin+part1Len,pay_y2,link_text)
                linkLen = canvas.stringWidth(link_text, "Tahoma", 10)
                canvas.setStrokeColor(colors.blue)
                canvas.line(doc.leftMargin+part1Len, pay_y2 - 2, doc.leftMargin+part1Len + linkLen, pay_y2 - 2)

                canvas.setFillColor(colors.gray)
                canvas.drawString(doc.leftMargin+part1Len+linkLen,pay_y2,tel_text)


                # Payment logo and account details
                logo = Image.open(pay_path)
                lw, lh = logo.size
                # Compute full usable width on landscape page
                # page_width is already defined at the start of this function
                usable_width = page_width - doc.leftMargin - doc.rightMargin
                logo_w = usable_width
                logo_h = logo_w * (lh / float(lw))
                canvas.drawImage(pay_path, doc.leftMargin, pay_y2 - logo_h - 1*cm, logo_w, logo_h, mask='auto')

                try:
                    raw_bank = shared_df.iloc[0].get('BANK_ACCOUNT_NUM', '')
                    parts = raw_bank.split('~')
                    bsb = parts[0].split(':', 1)[1].strip() if len(parts) > 0 and ':' in parts[0] else 'UNKNOWN'
                    acct = parts[1].split(':', 1)[1].strip() if len(parts) > 1 and ':' in parts[1] else 'UNKNOWN'
                except Exception:
                    bsb = acct = 'UNKNOWN'
                bank_data = {
                    "Account Name:": shared_df.iloc[0]['BANK_ACCOUNT_NAME'],
                    "BSB:": bsb,
                    "Account No.:": acct
                }
                text = canvas.beginText(doc.leftMargin, pay_y2 - logo_h - 2 * cm)
                text.setFont("Tahoma", 10)
                text.setFillColor(colors.black)
                text.textLine('Electronic Funds Transfer (Preferred)')
                for key in bank_data:
                    text.textLine(clean_text(key))
                canvas.drawText(text)
                text = canvas.beginText(4.5 * cm, pay_y2 - logo_h - 2 * cm - 12)
                text.setFont("Tahoma", 10)
                text.setFillColor(colors.gray)
                for value in bank_data.values():
                    text.textLine(clean_text(value))
                canvas.drawText(text)

                # Credit payment block to the right of EFT details
                try:
                    LN = shared_df.iloc[0]['CC_FEE_TEXT'].split('~')
                    credit_y = pay_y2 - logo_h - 2 * cm  # align with EFT labels
                    credit_text = canvas.beginText(18 * cm, credit_y)
                    credit_text.setFont("Tahoma", 10)
                    credit_text.setFillColor(colors.black)
                    credit_text.textLine(clean_text(LN[0]))
                    credit_text.setFillColor(colors.gray)
                    credit_text.textLine(clean_text(LN[1]))
                    credit_text.textLine(clean_text(LN[2]))
                    # credit_text.textLine(clean_text(LN[2].split('using')[0]))
                    # credit_text.textLine(clean_text(LN[2].split('using')[1]))
                    canvas.drawText(credit_text)
                except Exception:
                    pass

            canvas.restoreState()

        for record in event['Records']:
            bucket_name = config.get("BUCKET")
            prefix = 'AU_Statements'
            try:
                message_body = record['body'].replace("transId:", '"transId":').replace("'", '"')
                message_body = record['body']
                message_body_dict = json.loads(message_body)
                transId = message_body_dict["transId"]
                print('For Account Number: ', transId)

                local_output_pdf = f"/tmp/statement.pdf"
                output_csv = f"/tmp/sd_test_meta.csv"
                output_json = f"/tmp/sd_meta_output.json"
                ######################### prepare data
                try:
                    start = time.time()
                    # Create the DataFrame with custom headers
                    data = getAPI(transId)
                    df = pd.read_csv(data, header=None)
                    df.columns = custom_headers[:len(df.columns)]
                    df = df.fillna('')
                    # Log received data headers and first row for debugging
                    try:
                        requestId = df.iloc[0]['REQUEST_ID']
                        # Convert TRX_DATE to datetime for display; leave DUE_DATE and STATEMENT_DATE as strings
                        df['TRX_DATE'] = pd.to_datetime(df['TRX_DATE'], errors='coerce')

                        # --- Build PDF entirely with Platypus ---
                        # Create document
                        doc = BaseDocTemplate(local_output_pdf, pagesize=A4,
                                            leftMargin=1*cm, rightMargin=1*cm,
                                            topMargin=1*cm, bottomMargin=1*cm)
                        # Define portrait frame for page 1
                        # make df available to the header routine
                        shared_df = df
                        frame_portrait = Frame(
                            doc.leftMargin,
                            doc.bottomMargin,
                            doc.width,
                            doc.height,
                            id='portrait'
                        )
                        # Define landscape frame for page 2+ (reserve space at top for the header)
                        land_w, land_h = landscape(A4)
                        usable_width = land_w - doc.leftMargin - doc.rightMargin

                        # Calculate header height based on logo size + buffer for company details
                        try:
                            img = Image.open(logo_path)
                            lw, lh = img.size
                            logo_w = 5 * cm
                            logo_h = logo_w * (lh / float(lw))
                        except Exception:
                            logo_h = 0
                        reserved_top = doc.topMargin + logo_h + 5 * cm  # header + 5cm buffer

                        usable_height = land_h - doc.bottomMargin - reserved_top
                        frame_landscape = Frame(
                            doc.leftMargin,
                            doc.bottomMargin,
                            usable_width,
                            usable_height,
                            id='landscape_frame'
                        )
                        portrait_template = PageTemplate(
                            id='Portrait',
                            frames=frame_portrait,
                            pagesize=A4,
                            autoNextPageTemplate='Landscape'
                        )
                        landscape_template = PageTemplate(
                            id='Landscape',
                            frames=frame_landscape,
                            pagesize=landscape(A4),
                            onPage=page2onwardsheaderlandscape
                        )
                        # Add portrait, landscape, and last-page templates
                        doc.addPageTemplates([
                            portrait_template,
                            landscape_template,
                            PageTemplate(
                                id='LastPage',
                                frames=frame_landscape,
                                pagesize=landscape(A4),
                                onPage=page2onwardsheaderlandscape
                            )
                        ])
                        # print(">>> Number of PageTemplates defined:", len(doc.pageTemplates))
                        # for pt in doc.pageTemplates:
                        #     print(">>> PageTemplate registered:", pt.id)
                        normal = styles['Normal']
                        gray8_style = ParagraphStyle('gray', parent=normal, textColor=colors.gray, fontName='Tahoma', fontSize=8)
                        gray_style = ParagraphStyle('gray', parent=normal, textColor=colors.gray, fontName='Tahoma', fontSize=10)
                        gray8_style12 =  ParagraphStyle('gray', parent=normal, textColor=colors.gray, fontName='Tahoma', fontSize=8,leftIndent=65)
                        
                        story = []
                        # Explicitly set next page template to Portrait for the first page
                        story.append(NextPageTemplate('Portrait'))
                        abn_str = re.sub(r"[^\d]", "", str(df.iloc[0]['ABN']))
                        formatted_abn = re.sub(r"^(\d{2})(\d{3})(\d{3})(\d{3})$", r"\1 \2 \3 \4", abn_str)

                        # Page 1 two-column header (logo + company info | SOC logo + text)
                        logo = Image.open(logo_path)
                        logo_width, logo_height = logo.size
                        logo_aspect = float(logo_height / logo_width)
                        #create table content
                        header_table = Table([
                            [
                                [
                                    PlatypusImage(logo_path, width=4.5*cm, height=(4.5*cm)*(logo_aspect)),
                                    Paragraph(f"{clean_text(df.iloc[0]['LE'])} ABN: {formatted_abn}", gray8_style),
                                    Paragraph(clean_text(df.iloc[0]['LE_ADD'].replace('~', ',')), gray8_style)
                                ],
                                [
                                    PlatypusImage(soc_path, width=7*cm, height=(4*cm)*(logo_aspect)),
                                    Paragraph('Contact: Accounts Receivable<br/>T: 1800 188 655<br/> Click here for invoice enquiries<br/>www.teamglobalexp.com/invoice-enquiries',gray8_style12)
                                ]
                            ]
                        ], 
                        
                        colWidths=[doc.width*0.5, doc.width*0.5])                        
                        header_table.setStyle(TableStyle([
                            ('VALIGN', (0,0), (-1,-1), 'TOP'),
                            ('ALIGN',  (0,0), (0,0), 'LEFT'),
                            ('ALIGN',  (1,0), (1,0), 'RIGHT'),
                            ('LEFTPADDING',  (0,0), (-1,-1), 0),
                            ('RIGHTPADDING', (0,0), (-1,-1), 0),
                            ('TOPPADDING',   (0,0), (-1,-1), 0),
                            ('BOTTOMPADDING',(0,0), (-1,-1), 0),
                            ('RIGHTPADDING', (1,0), (1,0), 10)
                        ]))
                        story.append(header_table)
                        # Spacer to move summary table down by 1cm
                        story.append(Spacer(1, 1*cm))

                        # Two-column layout: Customer address on left, summary table on right
                        # Build address flowables
                        address_lines = [clean_text(df.iloc[0]['CUST_ACCT_NAME']),
                                        clean_text(df.iloc[0]['ADDRESS_LINE_1'])]
                        for line in ['ADDRESS_LINE_2','ADDRESS_LINE_3','ADDRESS_LINE_4']:
                            val = clean_text(df.iloc[0][line])
                            if val:
                                address_lines.append(val)
                        address_lines.append(f"{df.iloc[0]['CITY']} {df.iloc[0]['STATE']} {df.iloc[0]['POSTAL_CODE']}")
                        address_lines.append(clean_text(df.iloc[0]['COUNTRY'].upper()))
                        addr_flowables = []
                        for ln in address_lines:
                            addr_flowables.append(Paragraph(ln, gray_style))
                        # Format dates for display
                        trx_date_str = df.iloc[0]['TRX_DATE'].strftime('%d-%b-%y').upper() if pd.notna(df.iloc[0]['TRX_DATE']) else ''
                        # due_date_str = df.iloc[0]['DUE_DATE']  # use as-is string
                        # Account summary table (40% width on right side)
                        table_data = [
                            ['Statement Date:', pd.to_datetime(df.iloc[0]['STATEMENT_DATE']).strftime('%d-%b-%y').upper()],
                            ['Customer Account Number:', df.iloc[0]['ACCOUNT_NUMBER']],
                            ['Currency Code:', df.iloc[0]['CURRENCY_CODE']],
                            ['Overdue Balance:', f"${df.iloc[0]['TOTAL_PAYABLE']:,.2f}"],
                            ['Current Balance:', f"${df['BUCKET1'].sum():,.2f}"],
                            ['Total Balance:', f"${df.iloc[0]['TO_BALANCE']:,.2f}"]
                        ]
                        table_width = doc.width * 0.4
                        tbl = Table(table_data, colWidths=[table_width * 0.4, table_width * 0.4])
                        tbl.setStyle(TableStyle([
                            ('FONTNAME',   (0, 0), (-1, -1), 'Tahoma'),
                            ('FONTSIZE',   (0, 0), (-1, -1), 8),
                            ('ALIGN',      (0, 0), (0, -1), 'LEFT'),
                            ('ALIGN',      (1, 0), (1, -1), 'RIGHT'),
                            ('TEXTCOLOR',  (0, 0), (-1, -1), colors.gray),
                            ('TEXTCOLOR',  (1, -3), (-1, -1), colors.black),
                        ]))
                        # Combine into a container table
                        combo = Table([[addr_flowables, tbl]], colWidths=[doc.width * 0.6, doc.width * 0.4])
                        combo.setStyle(TableStyle([
                            ('VALIGN', (0,0), (-1,-1), 'TOP'),
                            ('LEFTPADDING',   (0,0), (-1,-1), 0),
                            ('RIGHTPADDING',  (0,0), (-1,-1), 0),
                            ('TOPPADDING',    (0,0), (-1,-1), 0),
                            ('BOTTOMPADDING', (0,0), (-1,-1), 0),
                        ]))
                        story.append(combo)
                        story.append(Spacer(1, 0.5*cm))

                        # Ageing summary table
                        aging = df.groupby('TRANSACTION_TYPE').agg({
                            'BUCKET1':'sum','BUCKET2':'sum','BUCKET3':'sum',
                            'BUCKET4':'sum','BUCKET5':'sum','OUTSTANDING_AMT':'sum'
                        }).reset_index()

                        table_data2 = [['Statement Summary']+['']*6,
                                    ['','Current','1-30 Days','31-60 Days','61-90 Days','Over 90 Days','Total Balance']]
                        totals = aging[['BUCKET1','BUCKET2','BUCKET3','BUCKET4','BUCKET5','OUTSTANDING_AMT']].sum()
                        table_data2.append([
                            'Total Balance',
                            f"${totals['BUCKET1']:,.2f}",
                            f"${totals['BUCKET2']:,.2f}",
                            f"${totals['BUCKET3']:,.2f}",
                            f"${totals['BUCKET4']:,.2f}",
                            f"${totals['BUCKET5']:,.2f}",
                            f"${totals['OUTSTANDING_AMT']:,.2f}"]) 

                        total_width2 = doc.width * (5/7)
                        tbl2 = Table(table_data2, colWidths=[total_width2 * 0.25, total_width2 * 0.19,total_width2 * 0.19,
                        total_width2 * 0.19,total_width2 * 0.19,total_width2 * 0.19,total_width2 * 0.19],repeatRows=2)
                        tbl2.setStyle(TableStyle([
                            ('GRID',        (0,0),(-1,-1), 1, colors.white),
                            ('SPAN',        (0,0),(-1,0)),
                            ('BACKGROUND',  (0,0),(-1,0), colors.HexColor("#005240")),
                            ('TEXTCOLOR',   (0,0),(-1,0), colors.white),
                            ('ALIGN',       (0,0),(0,-1), 'LEFT'),
                            ('FONTSIZE',    (0,0),(0,-1), 10),
                            ('BACKGROUND',  (0,1),(-1,1), colors.HexColor("#F3EDD9")),
                            ('BACKGROUND',  (0,2),(-1,-2), colors.HexColor("#FAFAF5")),
                            ('BACKGROUND',  (0,-1),(-1,-1), colors.HexColor("#F3EDD9")),
                            ('TEXTCOLOR',   (0,1),(-1,-1), colors.gray),
                            ('FONTNAME',    (0,0),(-1,-1), 'Tahoma'),
                            ('FONTSIZE',    (0,0),(-1,-1), 8),
                            ('ALIGN',       (0,1),(-1,-1), 'LEFT'),
                            ('ALIGN',       (1,1), (-1,-1), 'RIGHT'),
                            ('VALIGN',      (0,0),(-1,-1), 'MIDDLE'),
                        ]))
                        story.append(tbl2)
                        story.append(Spacer(1, 0.5*cm))
                        table_data3 = [['Open Credits and Unapplied Payments (included above)','Amount'],
                                    ['Open Credits',f"${df.iloc[0]['OPEN_CREDIT']:,.2f}"],
                                    ['Unapplied Payments',f"${df.iloc[0]['UNAPPLIED_PAYMENT']:,.2f}"]]

                        # Align open credits table width to the 4th column right edge of the aged table
                        total_width3 = doc.width * (4/7)
                        tbl3 = Table(table_data3, colWidths=[total_width3 * 0.7, total_width3 * 0.3])
                        tbl3.setStyle(TableStyle([
                            ('GRID',(0,0),(-1,-1),1,colors.white),
                            ('BACKGROUND',(0,0),(-1,0),colors.HexColor("#F3EDD9")),
                            ('BACKGROUND',(0,1),(-1,-1),colors.HexColor("#FAFAF5")),
                            ('TEXTCOLOR',(0,0),(-1,-1), colors.gray),
                            ('FONTNAME',(0,0),(-1,-1),'Tahoma'),
                            ('FONTSIZE',(0,0),(-1,-1),8),
                            ('ALIGN',(0,0),(-1,0),'LEFT'),
                            ('ALIGN',(1,0),(-1,-1),'RIGHT'),
                            ('VALIGN',(0,0),(-1,-1),'MIDDLE')
                        ]))
                        tbl3.hAlign = 'LEFT'
                        story.append(tbl3)
                        story.append(Spacer(1, 0.5*cm))

                        # Explanatory note
                        note = Paragraph(
                            "This statement is not regarded as a Tax Invoice and all balances are GST inclusive where applicable.",
                            ParagraphStyle('note', parent=normal, fontName='Tahoma', fontSize=10))
                        story.append(note)

                        # --- Switch to Landscape template and start a new page for Page 2 and onward ---
                        story.append(NextPageTemplate('Landscape'))
                        story.append(PageBreak())
                        # (Auto switch to landscape template for page 2; explicit NextPageTemplate/PageBreak removed)
                        
                        filtered_rows = df[df['CONS_TRX_NUM'].notnull()]
                        if not filtered_rows.empty:
                            # --- Statement Details table (repeatable) is commented out ---
                            details_data = [
                                ['Statement Details'],
                                ['Document\nType','Bill Number','Transaction\nDate',
                                'Due Date','Transaction\nNumber','Status','Original Transaction\nAmount','Total Balance']
                            ]
                            # For layout testing, repeat the data enough times to span multiple pages
                            total = 0.00                        
                            # for i in range(max(30, len(df)*3)):  # repeat enough rows for multiple pages
                            for idx, row in filtered_rows.iterrows():
                                # idx = i % len(df)
                                # row = df1.iloc[idx]
                                total += float(f"{row.get('OUTSTANDING_AMT', 0)}")
                                tran_type = str(row.get('TRANSACTION_TYPE','')).replace('Toll','').strip()

                                details_data.append([
                                    row.get('DOC_TYPE',''),
                                    row.get('ACCOUNT_NUMBER',''),
                                    row['TRX_DATE'].strftime('%d-%b-%y').upper() if pd.notna(row['TRX_DATE']) else '',
                                    row.get('DUE_DATE',''),
                                    row.get('TRX_NUM',''),
                                    row.get('STATUS',''),
                                    f"${row.get('TRX_AMOUNT', 0):,.2f}",
                                    f"${row.get('OUTSTANDING_AMT', 0):,.2f}"
                                ])
                            #add Total Balance as last row with background colour  
                            details_data.append(['','','','','','','Total Balance',f"${total:,.2f}"])                        
                            # Calculate full landscape frame width minus margins
                            page_width_l = landscape(A4)[0] - 2*cm
                            col_width = page_width_l / 8
                            table_details = Table(details_data, colWidths=[col_width]*8, repeatRows=2)
                            table_details.setStyle(TableStyle([
                                ('GRID',(0,0),(-1,-1),1,colors.white),
                                ('SPAN',(0,0),(-1,0)),
                                ('BACKGROUND',(0,0),(-1,0),colors.HexColor("#005240")), #Statement Details
                                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                                ('ALIGN',     (0, 0), (-1, 0), 'LEFT'),
                                ('BACKGROUND',(0,1),(-1,1),colors.HexColor("#F3EDD9")), #table headers
                                ('BACKGROUND',(0,2),(-1,-1),colors.HexColor("#FAFAF5")),#table
                                ('TEXTCOLOR', (0,1), (-1,-1), colors.gray),
                                ('FONTNAME',(0,0),(-1,-1),'Tahoma'),
                                ('FONTSIZE',(0,0),(-1,-1),8),
                                ('ALIGN',(0,0),(-2,-1),'LEFT'),
                                ('ALIGN', (-2, 0), (-1, -1), 'RIGHT'),
                                ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
                                ('BACKGROUND',(0,-1),(-1,-1),colors.HexColor("#F3EDD9")) #Total Balance
                            ]))
                            story.append(table_details)
                            # Switch to LastPage template for final page content
                            story.append(NextPageTemplate('LastPage'))
                            story.append(PageBreak())
                        
                        # Add a small spacer to trigger drawing on the last page
                        story.append(Spacer(1, 0.1 * cm))


                        # Page 1: Portrait, no header. Page 2+: Landscape, header. Last page: draw_last_page at bottom.
                        try:
                            # print(">>> Starting document build...")
                            doc.build(story)
                            # print(">>> Finished document build...")
                        except Exception as e:
                            msg = "PDF generation failed:", str(e)
                            print(msg)
                            updateLOG('Statement',transId,404,msg,requestId)
                            return {"statusCode": 404, "body": msg} 
                            
                        numbered_pdf_path = "/tmp/sample_numbered.pdf"
                        add_page_numbers(local_output_pdf, numbered_pdf_path)

                        # Use numbered_pdf_path for S3 upload and email attachment
                        if os.path.exists(numbered_pdf_path):
                            # print(">>> PDF with page numbers exists at:", numbered_pdf_path)
                            local_output_pdf = numbered_pdf_path
                        # else:
                        #     print(">>> PDF with page numbers missing after add_page_numbers()")    
                        # if os.path.exists(local_output_pdf):

                        #     print(">>> PDF file exists at:", local_output_pdf)
                        # else:
                        #     print(">>> PDF file missing after c.save()")

                        local_pdf_copy = os.path.join(pickup_directory, 'local_output_pdf')

                        ############################## SAVE to S3 LOCATION ##############################################

                        s3 = boto3.client('s3')
                        temp_transaction_number = str(df.iloc[0]['ACCOUNT_NUMBER'])
                        temp_transaction_id = pd.to_datetime(df.iloc[0]['STATEMENT_DATE']).strftime('%d-%b-%Y').upper()
                        file_name = f"{temp_transaction_number}_{temp_transaction_id}"
                        folder_name = datetime.today().strftime('%Y-%m-%d') + '/'
                        #check if folder exist
                        response = s3.list_objects_v2(Bucket=bucket_name, Prefix=f'{prefix}/{folder_name}')
                        if 'Contents' not in response:
                            # Create the folder by uploading a zero-byte object
                            s3.put_object(Bucket=bucket_name, Key=f'{prefix}/{folder_name}')

                        try:
                            s3.upload_file(local_output_pdf, bucket_name, f'{prefix}/{folder_name}{file_name}.pdf')
                        except Exception as e:
                            msg = "Error in saving file:", str(e)
                            print(msg)
                            updateLOG('Statement',transId,404,msg,requestId)
                            return {"statusCode": 404, "body": msg}

                        ############################## CREATE CSV FILE ####################################
                        
                        # Map DataFrame columns to the new CSV columns
                        csv_data = pd.DataFrame({
                            "Statement Date": df.get("STATEMENT_DATE", ""),
                            "Business Unit": df.get("BUSINESS_UNIT", ""),
                            "Party Number": df.get("PARTY_NUMBER", ""),
                            "Customer Name": df.get("CUST_NAME", ""),
                            "Customer Account Number": df.get("ACCOUNT_NUMBER", ""),
                            "Customer Account Name": df.get("CUST_ACCT_NAME", ""),
                            "Trading Account Number": df.get("TRADING_ACCOUNT_NUMBER", ""),
                            "Customer Site Name": df.get("CUST_SITE_NAME", ""),
                            "Site Number": df.get("SITE_NUMBER", ""),
                            "Document Type": df.get("DOC_TYPE", ""),
                            "Invoice Number-Receipt Number-Credit Memo Number": df.get("TRX_NUM ", ""),
                            "Consolidated Invoice Number": df.get("CONS_TRX_NUM", ""),
                            "Transaction Type": df.get("TRANSACTION_TYPE", ""),
                            "Invoice Date-Receipt Date-Credit Memo Date": df.get("TRX_DATE", ""),
                            "Due Date": df.get("DUE_DATE", ""),
                            "Currency": df.get("CURRENCY_CODE", ""),
                            "Invoice Amount-Receipt-CM Amount": df.get("TRX_AMOUNT", ""),
                            "Outstanding Amount": df.get("OUTSTANDING_AMT", ""),
                            "Reference Number": df.get("REFERENCE_NUMBER ", ""),
                            "Status": df.get("STATUS", ""),
                            "Delivery": df.get("DELIVERY", ""),
                        })
                        csv_output_path = "/tmp/line_items.csv"
                        csv_data.to_csv(csv_output_path, index=False)
                        ############################## SAVE to S3 LOCATION ##############################################
                        try:
                            s3.upload_file(csv_output_path, bucket_name, f'{prefix}/{folder_name}{file_name}.csv')
                        except Exception as e:
                            msg = "Error in saving csv file:", str(e)
                            print(msg)
                            updateLOG('Statement',transId,404,msg,requestId)
                            return {"statusCode": 404, "body": msg}
                              
                        ########################## EMAIL ############################                            
                        try:
                            # print("Preparing email message construction...")
                            msg = None  # Fallback definition for msg in case of early exception
                            sts_client = boto3.client('sts')
                            assumed_role = sts_client.assume_role(
                                RoleArn = config.get("EMAIL.ROLE"),
                                RoleSessionName='SESSendEmailSession'
                            )
                            AWS_REGION = "ap-southeast-2"
                            client = boto3.client('ses',region_name=AWS_REGION,aws_access_key_id=assumed_role['Credentials']['AccessKeyId'],
                                aws_secret_access_key=assumed_role['Credentials']['SecretAccessKey'],
                                aws_session_token=assumed_role['Credentials']['SessionToken'])
                            #prepare email details    
                            SENDER = 'pdfexpress.noreply@teamglobalexp.com'
                            if config.get("ENV") == "UAT":
                                RECIPIENT = [addr.strip() for addr in config.get("TEST.EMAIL").split(';') if addr.strip()]
                            elif config.get("ENV") == "PROD":
                                RECIPIENT = [addr.strip() for addr in df.iloc[0]['EMAIL'].split(';') if addr.strip()]
                            else:
                                raise ValueError("Invalid ENV specified in configuration")
                            # print("Email recipients resolved:", RECIPIENT)
                            SUBJECT = f"Statement of Account for {df.iloc[0]['ACCOUNT_NUMBER']} {df.iloc[0]['CUST_ACCT_NAME']}  "
                            # The email body for recipients with non-HTML email clients.
                            BODY_TEXT = (" Hi...\r\n"                
                                        "Please find the attached statement below"
                                        )
                            # Construct email_json_data for HTML email
                            email_json_data = {
                                "Statement Date:": pd.to_datetime(df.iloc[0]['STATEMENT_DATE']).strftime('%d-%b-%y').upper(),
                                "Account Number:": df.iloc[0]['ACCOUNT_NUMBER'],
                                "Account Name:": df.iloc[0]['CUST_ACCT_NAME'],
                                "Account Balance:": f"${total:,.2f}"
                            }
                            # print("email_json_data used in email:", email_json_data)
                            # The HTML body of the email, wrapped in try-except to catch missing fields
                            try:
                                BODY_HTML = f"""<html>
                                                <head>
                                                <style>
                                                    body {{
                                                    background-color: #EDEBD9;
                                                    font-family: Tahoma, sans-serif;
                                                    color: #103600;
                                                    }}
                                                    .banner {{
                                                    background-color: #143201;
                                                    padding: 10px;
                                                    text-align: center;
                                                    }}
                                                    .entity-info {{
                                                    margin: 20px;
                                                    color: #103600;
                                                    font-size: 14px;
                                                    }}
                                                    .greeting {{
                                                    margin: 20px;
                                                    font-size: 16px;
                                                    color: #103600;
                                                    }}
                                                    .table-container {{
                                                    margin: 20px;
                                                    /* No background-color here, so table is transparent by default */
                                                    }}
                                                    table {{
                                                    border-collapse: collapse;
                                                    width: 60%;
                                                    font-size: 14px;
                                                    background-color: transparent;
                                                    }}
                                                    td {{
                                                    padding: 8px;
                                                    border: 1px solid #000000;
                                                    background-color: #EDEBD9;
                                                    }}
                                                    /* The .label class is now redundant, but keep font-weight for labels if desired */
                                                    td.label {{
                                                    font-weight: bold;
                                                    }}
                                                </style>
                                                </head>
                                                <body>
                                                    <div class="banner">
                                                    <img src="cid:logo" alt="Team Global Express" style="max-height: 100px;" />
                                                    </div>
                                                <div class="entity-info">
                                                    <div>{clean_text(df.iloc[0]['LE'])} ABN: {formatted_abn}</div>
                                                    <div>{clean_text(df.iloc[0]['LE_ADD'].replace('~', ','))}</div>
                                                </div>
                                                <div class="greeting">
                                                    <p>Dear Customer,</p>
                                                    <p>Please find attached your Statement of Account.</p>
                                                </div>
                                                    <div class="table-container">
                                                    <table>
                                                    <tr><td class="label">Date</td><td>{email_json_data["Statement Date:"]}</td></tr>
                                                    <tr><td class="label">Account Number</td><td>{email_json_data["Account Number:"]}</td></tr>
                                                    <tr><td class="label">Account Name</td><td>{email_json_data["Account Name:"]}</td></tr>
                                                    <tr><td class="label">Account Balance</td><td>{email_json_data["Account Balance:"]}</td></tr>                                        
                                                    </table>
                                                </div>

                                                    <div class="footer-text" style="margin: 40px 20px 20px 20px; font-size: 14px; color: #103600;">
                                                    <p>{clean_text(df.iloc[0]['LOOKUP_TEXT'].split(':')[1]).replace(
                                                            'gss.remittances@teamglobalexp.com',
                                                            '<a href="mailto:gss.remittances@teamglobalexp.com" style="color:blue;">gss.remittances@teamglobalexp.com</a>'
                                                        )}                                                   
                                                    </p>
                                                    <br/>
                                                    <p><strong>FOR ACTION</strong></p>
                                                    <p>From 27 July 2023, all invoices and statement of accounts will be sent to you from 
                                                    <a href="mailto:pdfexpress.noreply@teamglobalexp.com" style="color:blue;">pdfexpress.noreply@teamglobalexp.com</a>. 
                                                    Please update and whitelist this new email address in your system.</p>
                                                    <p>For more info, please visit 
                                                    <a href="https://www.teamglobalexp.com/business-updates" style="color:blue;">www.teamglobalexp.com/business-updates</a>.</p>
                                                    <p><strong>Questions?</strong></p>
                                                    <p>We're here to help. If you require assistance, please call 1800 188 655 or visit 
                                                    <a href="https://www.teamglobalexp.com/invoice-enquiries" style="color:blue;">www.teamglobalexp.com/invoice-enquiries</a>.</p>
                                                    <p>Thank you for your ongoing support.</p>
                                                    <p>Regards,<br/>Team Global Express</p>
                                                    </div>
                                                </body>
                                                <div style="height: 20px;"></div> <!-- spacer line -->
                                                <div style="background-color: #143201; color: white; text-align: center; padding: 10px; font-size: 12px;">
                                                    This email is auto generated. Please do not reply to this email.<br><br>
                                                    Copyright © Team Global Express Pty Ltd. All Rights Reserved.
                                                </div>
                                                </html>"""
                            except Exception as html_error:
                                # print("Error constructing HTML body:", html_error)
                                msg = "Error in construction HTML body:", str(html_error)
                                print(msg)
                                updateLOG('Statement',transId,404,msg,requestId)
                                return {"statusCode": 404, "body": msg}
                                
                            CHARSET = "UTF-8"
                            
                            # Define the attachment to be send
                            attachment = local_output_pdf
                            # Check if attachment exists before attempting to attach
                            if not os.path.exists(attachment):
                                msg = "Attachment not found:", str(e)
                                print(msg)
                                return {"statusCode": 404, "body": msg}
                            # Create a multipart/mixed parent container.
                            msg = MIMEMultipart('mixed')
                            # Add subject, from and to lines.
                            msg['Subject'] = SUBJECT
                            msg['From'] = SENDER
                            # print("RECIPIENT type:", type(RECIPIENT), "value:", RECIPIENT)
                            msg['To'] = ", ".join(RECIPIENT) if isinstance(RECIPIENT, list) else RECIPIENT
                            # Create a multipart/alternative child container.
                            msg_body = MIMEMultipart('alternative')
                            # Encode the text and HTML content and set the character encoding. This step is
                            # necessary if you're sending a message with characters outside the ASCII range.
                            textpart = MIMEText(BODY_TEXT, 'plain', CHARSET)
                            htmlpart = MIMEText(BODY_HTML, 'html', CHARSET)
                            # Add the text and HTML parts to the child container.
                            msg_body.attach(textpart)
                            msg_body.attach(htmlpart)
                            # Define the attachment part and encode it using MIMEApplication.
                            att = MIMEApplication(open(attachment, 'rb').read())
                            # Add a header to tell the email client to treat this part as an attachment,
                            # and to give the attachment a name.
                            att.add_header('Content-Disposition','attachment',filename=f'{file_name}.pdf')
                            # Attach the multipart/alternative child container to the multipart/mixed
                            # parent container.
                            msg.attach(msg_body)
                            # Add the attachment to the parent container.
                            msg.attach(att)
                            # Attach the CSV file
                            csv_attachment_path = "/tmp/line_items.csv"
                            with open(csv_attachment_path, 'rb') as csvfile:
                                csv_att = MIMEApplication(csvfile.read(), _subtype='csv')
                                csv_att.add_header('Content-Disposition', 'attachment', filename=f"{file_name}.csv")
                                msg.attach(csv_att)
                            # Attach the logo image for inline use in HTML
                            with open(eml_logo_path, 'rb') as logo_file:
                                logo_data = logo_file.read()
                                image = MIMEImage(logo_data)
                                image.add_header('Content-ID', '<logo>')
                                image.add_header('Content-Disposition', 'inline', filename='eml.png')
                                msg.attach(image)
                            # Try to send the email.
                        except Exception as e:
                            msg = "Error in preparing email data:", str(e)
                            print(msg)
                            updateLOG('Statement',transId,404,msg,requestId)
                            return {"statusCode": 404, "body": msg}
                        try:
                            # PRINT_OPTION = df.iloc[0]['PRINTING_OPTION']
                            DELIVERY_MODE = df.iloc[0]['DELIVERY']
                            # print('Delivery mode:',DELIVERY_MODE)
                            #Provide the contents of the email.
                            if (
                                msg is not None
                                # and PRINT_OPTION == "New"
                                and DELIVERY_MODE
                            ):                                
                                response = client.send_raw_email(
                                    Destinations=RECIPIENT,
                                    RawMessage={
                                        'Data': msg.as_string(),
                                    },
                                    Source=SENDER
                                )                                
                            else:
                                msg = "Email construction failure or customer requested reprint only; no email sent. msg is None.", str(e)
                                print(msg)
                                return {"statusCode": 404, "body": msg}
                                
                        # Display an error if something goes wrong.
                        except ClientError as e:
                            msg = "Error in email:", str(e)
                            print(msg)
                            updateLOG('Statement',transId,404,msg,requestId) 
                            return {"statusCode": 404, "body": msg}
                        else:
                            print('email res', response)
                            
                        ###########################Creating JSON and Uploading to CIP############################
                        try:    
                            #create metadata
                            flag = False
                            if flag == True:
                                token = get_valid_bearer_token()
                                key = api_key(token)
                            mapped_json_obj = {}
                            df1 = pd.read_csv(csv_path)
                            # print("CSV headers loaded for mapping:", df1.columns.tolist())
                            for cip, ebs in zip(df1['CIP'], df1['EBS']):
                                value = df.loc[0, ebs]
                                if pd.isna(value) or value == '':
                                    mapped_json_obj[cip] = None
                                elif isinstance(value, (np.integer, int, float)):
                                    mapped_json_obj[cip] = int(value)
                                else:
                                    mapped_json_obj[cip] = value
                            
                            mapped_json_obj['fileName'] = f'{file_name}.pdf'
                            # Add 'srcDid' and handle creationDate
                            mapped_json_obj['srcDid'] = str(uuid.uuid4())[:30]                        
                            mapped_json_obj['objFileContents'] = {'file': encode_pdf_to_base64(local_output_pdf)}
                            mapped_json_obj['documentType'] = 'statement'
                         
                            if mapped_json_obj.get('statementDate') is not None:
                                date_str = mapped_json_obj['statementDate']
                                # print(date_str)
                                try:                                    
                                    date_obj = datetime.strptime(date_str, "%d-%b-%Y")
                                    # Convert to desired form
                                    mapped_json_obj['statementDate'] = date_obj.strftime("%m/%d/%Y %I:%M:%S %p")
                                    # print(mapped_json_obj['statementDate'])
                                except ValueError as e:
                                    print(f"Error converting statementDate: {e}")

                            if mapped_json_obj.get('creationDate') is None:
                                mapped_json_obj['creationDate'] = mapped_json_obj.get('statementDate')
                            
                            # print(mapped_json_obj)                    
                            try:
                                if flag == True:
                                    cip_upload(mapped_json_obj,key)
                            except Exception as e:
                                msg = "Error in CIP UPLOAD:", str(e)
                                print(msg)
                                updateLOG('Statement',transId,404,msg,requestId)
                                return {"statusCode": 404, "body": msg}
                            # Prepare metadata and upload CSV to CIP
                            # try:
                            #     csv_json_obj = copy.deepcopy(mapped_json_obj)
                            #     csv_json_obj['fileName'] = f"{file_name}.csv"
                            #     csv_json_obj['srcDid'] = str(uuid.uuid4())[:30]  # New srcDid for CSV
                            #     csv_json_obj['objFileContents'] = {'file': encode_pdf_to_base64(csv_output_path)}
                            #     cip_upload(csv_json_obj, key)
                            # except Exception as e:
                            #     msg = "Error in CIP UPLOAD (CSV):", str(e)
                            #     print(msg)
                            #     updateLOG('Invoice',transId,404,msg,requestId)
                            #     return {"statusCode": 404, "body": msg}
                        except Exception as e:
                            msg = "Error in creating json object:", str(e)
                            print(msg)                           
                            updateLOG('Statement',transId,404,msg,requestId)
                            return {"statusCode": 404, "body": msg}                       

                    except Exception as e:
                        msg = "Error in PDF generation:", str(e)
                        print(msg)
                        updateLOG('Statement',transId,404,msg,requestId)
                        return {"statusCode": 404, "body": msg}
                    end = time.time()
                    total = end - start
                    print(f"Total execution time is: {total:.2f} seconds")
                except Exception as e:
                    msg = "Error in querying DB:", str(e)
                    print(msg)
                    updateLOG('Statement',transId,404,msg,requestId)
                    return {"statusCode": 404, "body": msg}                    
            except Exception as e:
                msg = "Error in fetching event:", str(e)
                print(msg)
                updateLOG('Statement',transId,404,msg,requestId)
                return {"statusCode": 404, "body": msg} 
    # update LOG Table
    updateLOG('Statement',transId,200,'Statement Success!',requestId)
    # --- POST invoice update to EBS API after successful email and CIP upload 
    try:
        updateEBS(transId)                            
        # print("Successfully posted invoice update to EBS API.")
    except Exception as e:
        msg = "Error posting invoice update to EBS API:", str(e)
        print(msg)
        updateLOG('Statement',transId,404,msg,requestId)
        return {"statusCode": 404, "body": msg}           
    return {
        'statusCode': 200,
        'body': f'PDF successfully uploaded to {bucket_name}/{prefix}'
    }

