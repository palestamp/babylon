# Cost Graph Market Value Enhancement - Implementation Tasks

## High Priority Tasks

### 1. Market Value Data Retrieval Logic (REQ-001, REQ-002, REQ-003)
- **Requirements**: REQ-001, REQ-002, REQ-003
- **Description**: Implement logic to retrieve most recent PriceUpdate per book, use avg_price field, handle books without price updates
- **Dependencies**: PriceUpdate model, Book model relationships
- **Implementation**: Query optimization for latest price records per book

### 2. Cumulative Market Value Calculation (REQ-004, REQ-005)
- **Requirements**: REQ-004, REQ-005
- **Description**: Sum avg_price values and follow existing time-based aggregation approach
- **Dependencies**: Existing cost graph data generation logic
- **Implementation**: Mirror existing purchase cost aggregation patterns

### 3. Chart Integration (REQ-006, REQ-007)
- **Requirements**: REQ-006, REQ-007
- **Description**: Add Market Value series to existing chart with distinct visual styling
- **Dependencies**: Current library_cost_graph view, Vega-Lite configuration
- **Implementation**: Dual series chart with different colors/styling

## Medium Priority Tasks

### 4. Data Processing Edge Cases (REQ-012, REQ-013)
- **Requirements**: REQ-012, REQ-013
- **Description**: Handle multiple PriceUpdate records per book, convert cents to euros
- **Dependencies**: PriceUpdate data structure
- **Implementation**: Data validation and currency conversion

### 5. Chart Configuration Updates (REQ-008, REQ-009)
- **Requirements**: REQ-008, REQ-009
- **Description**: Add Market Value to legend and maintain 2-year time window
- **Dependencies**: Existing chart configuration
- **Implementation**: Legend updates and time window consistency

### 6. Timestamp-Based Inclusion Logic (REQ-010)
- **Requirements**: REQ-010
- **Description**: Include books based on price update dates within chart window
- **Dependencies**: Date filtering logic
- **Implementation**: Time-based data filtering

### 7. Performance Optimization (REQ-011, REQ-NF-001, REQ-NF-002)
- **Requirements**: REQ-011, REQ-NF-001, REQ-NF-002
- **Description**: Maintain existing performance parameters and optimize database queries
- **Dependencies**: Current performance benchmarks
- **Implementation**: Query optimization and caching strategies

### 8. Testing and Validation
- **Description**: Test market value feature with various data scenarios
- **Test Cases**: Books with/without price updates, multiple price records, edge cases
- **Implementation**: Unit tests and integration tests

## Low Priority Tasks

### 9. Visual Design Consistency (REQ-NF-003, REQ-NF-004)
- **Requirements**: REQ-NF-003, REQ-NF-004
- **Description**: Maintain visual clarity and responsive design behavior
- **Dependencies**: Existing UI/UX patterns
- **Implementation**: CSS and responsive design adjustments

### 10. Code Consistency (REQ-NF-005, REQ-NF-006)
- **Requirements**: REQ-NF-005, REQ-NF-006
- **Description**: Use existing Vega-Lite infrastructure and follow code patterns
- **Dependencies**: Current codebase patterns
- **Implementation**: Code review and pattern compliance

## Implementation Sequence

1. **Data Layer**: Implement market value data retrieval and calculation (Tasks 1-2)
2. **Processing**: Handle edge cases and data validation (Task 4)
3. **Visualization**: Integrate with existing chart infrastructure (Task 3)
4. **Configuration**: Update chart settings and performance optimizations (Tasks 5-7)
5. **Quality Assurance**: Testing, visual consistency, and code review (Tasks 8-10)

## Key Dependencies

- **Models**: Book, PriceUpdate models and their relationships
- **Views**: `library_cost_graph` view implementation
- **Frontend**: Vega-Lite charting infrastructure
- **Data**: Existing cost graph data generation patterns

## Success Criteria

- Market value series displays alongside purchase cost series
- Performance remains within existing parameters
- Visual design maintains clarity and consistency
- All EARS requirements (REQ-001 through REQ-NF-006) are implemented
- Comprehensive test coverage for various data scenarios