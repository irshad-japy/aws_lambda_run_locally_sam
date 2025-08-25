import unittest
from unittest.mock import patch, MagicMock, mock_open
import json
from io import StringIO
import lambda_pdf  # Replace with your filename (without .py)

class TestPDFLambda(unittest.TestCase):
    def setUp(self):
        self.sample_invoice_id = "INV123"
        self.mock_event = {
            "Records": [{
                "body": f"'transId': '{self.sample_invoice_id}'"
            }]
        }
        self.sample_csv = ",".join(["val"] * 100) + "\n" + ",".join(["" for _ in range(100)])
    
    @patch('lambda_pdf.requests.get')
    @patch('lambda_pdf.boto3.client')
    @patch('lambda_pdf.Image.open')
    @patch('lambda_pdf.canvas.Canvas')
    def test_lambda_handler_success(
        self, mock_canvas, mock_image_open, mock_boto3_client, mock_requests_get
    ):
        # Mock HTTP response from getAPI
        mock_resp = MagicMock()
        mock_resp.text = self.sample_csv
        mock_requests_get.return_value = mock_resp

        # Mock S3 upload
        mock_s3 = MagicMock()
        mock_boto3_client.return_value = mock_s3

        # Mock canvas methods
        mock_canvas_instance = MagicMock()
        mock_canvas.return_value = mock_canvas_instance

        # Mock image open
        mock_img = MagicMock()
        mock_img.size = (100, 100)
        mock_image_open.return_value = mock_img

        result = lambda_pdf.lambda_handler(self.mock_event, None)

        self.assertEqual(result['statusCode'], 200)
        self.assertIn("successfully uploaded", result['body'])
        mock_s3.upload_file.assert_called_once()
        mock_canvas_instance.save.assert_called_once()
    
    @patch('lambda_pdf.requests.get')
    def test_getAPI_returns_none_on_http_error(self, mock_get):
        mock_get.side_effect = lambda_pdf.requests.exceptions.HTTPError("404 Error")
        result = lambda_pdf.getAPI("some-id")
        self.assertIsNone(result)

    @patch('lambda_pdf.requests.get')
    def test_getAPI_returns_none_on_empty_response(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.text = "   "
        mock_get.return_value = mock_resp
        result = lambda_pdf.getAPI("some-id")
        self.assertIsNone(result)

if __name__ == '__main__':
    unittest.main()
    