# Cost Graph Market Value Enhancement Requirements

## Overview

This specification defines the requirements for enhancing the existing "Library Cost Over Time" chart by adding a market value data series that displays the cumulative price of the library based on the most recent PriceUpdate average prices for each book.

## Functional Requirements

### Market Value Data Generation

REQ-001: When generating cost graph data, the Babylon system shall retrieve the most recent PriceUpdate record for each book based on the latest timestamp.

REQ-002: When calculating market value for a book, the Babylon system shall use the avg_price field from the most recent PriceUpdate record.

REQ-003: If a book has no PriceUpdate records, the Babylon system shall exclude that book from the market value calculation.

REQ-004: The Babylon system shall calculate the cumulative market value by summing the avg_price values from all books with PriceUpdate records at each data point in time.

REQ-005: When generating market value data points, the Babylon system shall follow the same time-based aggregation approach as the existing purchase cost implementation.

### Chart Visualization Enhancement

REQ-006: The Babylon system shall add a "Market Value" data series to the existing "Library Cost Over Time" chart.

REQ-007: The Babylon system shall display both the original purchase-based cost series and the new market value series on the same chart with distinct visual styling.

REQ-008: The Babylon system shall include "Market Value" as a labeled series in the chart legend.

REQ-009: The Babylon system shall maintain the existing 2-year time window for the enhanced chart.

REQ-010: When a book's price update timestamp falls within the chart time window, the Babylon system shall include that book's market value contribution starting from the price update date.

### Data Consistency and Performance

REQ-011: The Babylon system shall maintain the same data filtering and performance optimizations as the existing cost graph implementation.

REQ-012: When processing market value data, the Babylon system shall handle the case where books have multiple PriceUpdate records by using only the most recent record per book.

REQ-013: The Babylon system shall convert avg_price values from cents to euros for display consistency with the existing cost series.

## Non-Functional Requirements

### Performance

REQ-NF-001: The Babylon system shall generate the enhanced cost graph data within the same performance parameters as the current implementation.

REQ-NF-002: The Babylon system shall limit database queries for PriceUpdate data to maintain acceptable response times.

### Usability

REQ-NF-003: The Babylon system shall maintain visual clarity by using distinct colors and styling for the purchase cost and market value series.

REQ-NF-004: The Babylon system shall preserve the existing responsive design behavior of the cost graph.

### Maintainability

REQ-NF-005: The Babylon system shall implement the market value feature using the existing Vega-Lite chart infrastructure.

REQ-NF-006: The Babylon system shall maintain consistency with existing code patterns and data processing approaches.

## Implementation Status: **Implemented**

- [x] REQ-001: Retrieve most recent PriceUpdate per book
- [x] REQ-002: Use avg_price for market value calculation
- [x] REQ-003: Handle books without PriceUpdate records
- [x] REQ-004: Calculate cumulative market value
- [x] REQ-005: Follow existing time-based aggregation
- [x] REQ-006: Add Market Value series to chart
- [x] REQ-007: Display dual series with distinct styling
- [x] REQ-008: Include Market Value in chart legend
- [x] REQ-009: Maintain 2-year time window
- [x] REQ-010: Handle price update timestamps within window
- [x] REQ-011: Maintain existing performance optimizations
- [x] REQ-012: Handle multiple PriceUpdate records per book
- [x] REQ-013: Convert cents to euros for display
- [x] REQ-NF-001: Maintain performance parameters
- [x] REQ-NF-002: Optimize database queries
- [x] REQ-NF-003: Maintain visual clarity
- [x] REQ-NF-004: Preserve responsive design
- [x] REQ-NF-005: Use existing Vega-Lite infrastructure
- [x] REQ-NF-006: Maintain code consistency

## Dependencies

- Existing cost graph implementation (`library_cost_graph` view)
- PriceUpdate model with avg_price field
- Vega-Lite charting infrastructure
- Book model relationship to PriceUpdate